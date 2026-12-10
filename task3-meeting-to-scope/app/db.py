"""Async SQLite repository for Task 3 projects, transcripts, SOWs, estimates, proposals, and diffs."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import aiosqlite

from app.models import (
    ChangeDiffReport,
    FeasibilityItem,
    HealthStats,
    MeetingType,
    ProjectDetailResponse,
    ProjectSummary,
    ProposalDoc,
    ScopeOfWorkDoc,
    SOWVersionRecord,
    TranscriptAnalysisOutput,
    TranscriptChunk,
    TranscriptRecord,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS projects (
    project_id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    client_name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    approved_baseline_sow_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transcripts (
    transcript_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    title TEXT NOT NULL,
    meeting_type TEXT NOT NULL CHECK (meeting_type IN ('discovery', 'followup')),
    raw_text TEXT NOT NULL,
    chunks_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sow_versions (
    sow_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    transcript_id TEXT NOT NULL,
    version_number INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('draft', 'approved', 'client_ready_sent')),
    model_used TEXT NOT NULL,
    analysis_json TEXT NOT NULL,
    feasibility_json TEXT NOT NULL,
    sow_json TEXT NOT NULL,
    approved_by TEXT,
    approved_at TEXT,
    approval_notes TEXT,
    sent_at TEXT,
    total_input_tokens INTEGER NOT NULL DEFAULT 0,
    total_output_tokens INTEGER NOT NULL DEFAULT 0,
    estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE,
    FOREIGN KEY (transcript_id) REFERENCES transcripts(transcript_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS task_estimates (
    estimate_id TEXT PRIMARY KEY,
    sow_id TEXT NOT NULL,
    req_key TEXT NOT NULL,
    title TEXT NOT NULL,
    classification TEXT NOT NULL,
    hours_low REAL NOT NULL,
    hours_likely REAL NOT NULL,
    hours_high REAL NOT NULL,
    assumptions TEXT NOT NULL,
    FOREIGN KEY (sow_id) REFERENCES sow_versions(sow_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id TEXT PRIMARY KEY,
    sow_id TEXT NOT NULL UNIQUE,
    executive_summary TEXT NOT NULL,
    timeline_weeks INTEGER NOT NULL,
    client_ready_markdown TEXT NOT NULL,
    proposal_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (sow_id) REFERENCES sow_versions(sow_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS change_diffs (
    diff_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    baseline_sow_id TEXT NOT NULL,
    followup_sow_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    added_count INTEGER NOT NULL DEFAULT 0,
    modified_count INTEGER NOT NULL DEFAULT 0,
    removed_count INTEGER NOT NULL DEFAULT 0,
    out_of_scope_count INTEGER NOT NULL DEFAULT 0,
    hours_delta_likely REAL NOT NULL DEFAULT 0.0,
    diff_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (project_id) REFERENCES projects(project_id) ON DELETE CASCADE
);
"""


class ScopeDatabase:
    """Async SQLite store managing all Task 3 projects, SOWs, approvals, and diffs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    async def initialize(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.executescript(SCHEMA_SQL)
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("ScopeDatabase has not been initialized.")
        return self._conn

    async def get_health_stats(self) -> HealthStats:
        p = await (await self.conn.execute("SELECT COUNT(*) AS c FROM projects")).fetchone()
        t = await (await self.conn.execute("SELECT COUNT(*) AS c FROM transcripts")).fetchone()
        s = await (await self.conn.execute("SELECT COUNT(*) AS c FROM sow_versions")).fetchone()
        a = await (
            await self.conn.execute(
                "SELECT COUNT(*) AS c FROM sow_versions WHERE status IN ('approved', 'client_ready_sent')"
            )
        ).fetchone()
        d = await (await self.conn.execute("SELECT COUNT(*) AS c FROM change_diffs")).fetchone()
        return HealthStats(
            total_projects=int(p["c"]) if p else 0,
            total_transcripts=int(t["c"]) if t else 0,
            total_sows=int(s["c"]) if s else 0,
            approved_sows=int(a["c"]) if a else 0,
            change_diffs=int(d["c"]) if d else 0,
        )

    async def create_project(
        self, *, name: str, client_name: str, description: str
    ) -> tuple[ProjectSummary, bool]:
        """Create a project or return existing if name already matches (idempotent seeding)."""
        existing = await self.conn.execute("SELECT * FROM projects WHERE name = ?", (name,))
        row = await existing.fetchone()
        if row is not None:
            summary = await self.get_project_summary(row["project_id"])
            assert summary is not None
            return summary, False

        project_id = f"prj_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        await self.conn.execute(
            """
            INSERT INTO projects (project_id, name, client_name, description, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (project_id, name, client_name, description, now, now),
        )
        await self.conn.commit()
        summary = await self.get_project_summary(project_id)
        assert summary is not None
        return summary, True

    async def get_project_summary(self, project_id: str) -> ProjectSummary | None:
        cursor = await self.conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM transcripts t WHERE t.project_id = p.project_id) AS t_cnt,
                   (SELECT COUNT(*) FROM sow_versions s WHERE s.project_id = p.project_id) AS s_cnt
            FROM projects p
            WHERE p.project_id = ?
            """,
            (project_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return ProjectSummary(
            project_id=row["project_id"],
            name=row["name"],
            client_name=row["client_name"],
            description=row["description"],
            approved_baseline_sow_id=row["approved_baseline_sow_id"],
            transcript_count=int(row["t_cnt"]),
            sow_count=int(row["s_cnt"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    async def list_projects(self) -> list[ProjectSummary]:
        cursor = await self.conn.execute(
            """
            SELECT p.*,
                   (SELECT COUNT(*) FROM transcripts t WHERE t.project_id = p.project_id) AS t_cnt,
                   (SELECT COUNT(*) FROM sow_versions s WHERE s.project_id = p.project_id) AS s_cnt
            FROM projects p
            ORDER BY p.created_at DESC, p.rowid DESC
            """
        )
        rows = await cursor.fetchall()
        return [
            ProjectSummary(
                project_id=r["project_id"],
                name=r["name"],
                client_name=r["client_name"],
                description=r["description"],
                approved_baseline_sow_id=r["approved_baseline_sow_id"],
                transcript_count=int(r["t_cnt"]),
                sow_count=int(r["s_cnt"]),
                created_at=r["created_at"],
                updated_at=r["updated_at"],
            )
            for r in rows
        ]

    async def add_transcript(
        self,
        *,
        project_id: str,
        title: str,
        meeting_type: MeetingType,
        raw_text: str,
        chunks: list[TranscriptChunk],
    ) -> tuple[TranscriptRecord, bool]:
        existing = await (
            await self.conn.execute(
                "SELECT * FROM transcripts WHERE project_id = ? AND title = ?",
                (project_id, title),
            )
        ).fetchone()
        if existing is not None:
            return (
                TranscriptRecord(
                    transcript_id=existing["transcript_id"],
                    project_id=existing["project_id"],
                    title=existing["title"],
                    meeting_type=existing["meeting_type"],
                    raw_text=existing["raw_text"],
                    chunks=[TranscriptChunk(**c) for c in json.loads(existing["chunks_json"])],
                    created_at=existing["created_at"],
                ),
                False,
            )

        transcript_id = f"trn_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()
        await self.conn.execute(
            """
            INSERT INTO transcripts (transcript_id, project_id, title, meeting_type, raw_text, chunks_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transcript_id,
                project_id,
                title,
                meeting_type,
                raw_text,
                json.dumps([c.model_dump() for c in chunks]),
                now,
            ),
        )
        await self.conn.execute(
            "UPDATE projects SET updated_at = ? WHERE project_id = ?", (now, project_id)
        )
        await self.conn.commit()
        rec = await self.get_transcript(transcript_id)
        assert rec is not None
        return rec, True

    async def get_transcript(self, transcript_id: str) -> TranscriptRecord | None:
        row = await (
            await self.conn.execute(
                "SELECT * FROM transcripts WHERE transcript_id = ?", (transcript_id,)
            )
        ).fetchone()
        if row is None:
            return None
        return TranscriptRecord(
            transcript_id=row["transcript_id"],
            project_id=row["project_id"],
            title=row["title"],
            meeting_type=row["meeting_type"],
            raw_text=row["raw_text"],
            chunks=[TranscriptChunk(**c) for c in json.loads(row["chunks_json"])],
            created_at=row["created_at"],
        )

    async def save_sow_bundle(
        self,
        *,
        project_id: str,
        transcript_id: str,
        model_used: str,
        analysis: TranscriptAnalysisOutput,
        feasibility: list[FeasibilityItem],
        sow: ScopeOfWorkDoc,
        proposal: ProposalDoc,
        total_input_tokens: int,
        total_output_tokens: int,
        estimated_cost_usd: float,
        latency_ms: int,
    ) -> SOWVersionRecord:
        ver_row = await (
            await self.conn.execute(
                "SELECT COALESCE(MAX(version_number), 0) AS max_v FROM sow_versions WHERE project_id = ?",
                (project_id,),
            )
        ).fetchone()
        next_version = (int(ver_row["max_v"]) if ver_row else 0) + 1
        sow_id = f"sow_{uuid.uuid4().hex[:10]}"
        proposal_id = f"prp_{uuid.uuid4().hex[:10]}"
        now = utc_now_iso()

        await self.conn.execute(
            """
            INSERT INTO sow_versions (
                sow_id, project_id, transcript_id, version_number, status, model_used,
                analysis_json, feasibility_json, sow_json,
                total_input_tokens, total_output_tokens, estimated_cost_usd, latency_ms, created_at
            ) VALUES (?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sow_id,
                project_id,
                transcript_id,
                next_version,
                model_used,
                analysis.model_dump_json(),
                json.dumps([f.model_dump() for f in feasibility]),
                sow.model_dump_json(),
                total_input_tokens,
                total_output_tokens,
                estimated_cost_usd,
                latency_ms,
                now,
            ),
        )

        for est in sow.estimates:
            await self.conn.execute(
                """
                INSERT INTO task_estimates (
                    estimate_id, sow_id, req_key, title, classification,
                    hours_low, hours_likely, hours_high, assumptions
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"est_{uuid.uuid4().hex[:10]}",
                    sow_id,
                    est.req_key,
                    est.title,
                    est.classification,
                    est.hours_low,
                    est.hours_likely,
                    est.hours_high,
                    est.assumptions,
                ),
            )

        await self.conn.execute(
            """
            INSERT INTO proposals (
                proposal_id, sow_id, executive_summary, timeline_weeks,
                client_ready_markdown, proposal_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                proposal_id,
                sow_id,
                proposal.executive_summary,
                proposal.timeline_weeks,
                proposal.client_ready_markdown,
                proposal.model_dump_json(),
                now,
            ),
        )
        await self.conn.execute(
            "UPDATE projects SET updated_at = ? WHERE project_id = ?", (now, project_id)
        )
        await self.conn.commit()
        rec = await self.get_sow(sow_id)
        assert rec is not None
        return rec

    async def get_sow(self, sow_id: str) -> SOWVersionRecord | None:
        row = await (
            await self.conn.execute(
                """
                SELECT s.*, p.proposal_json
                FROM sow_versions s
                JOIN proposals p ON p.sow_id = s.sow_id
                WHERE s.sow_id = ?
                """,
                (sow_id,),
            )
        ).fetchone()
        if row is None:
            return None
        return self._map_sow_row(row)

    def _map_sow_row(self, row: aiosqlite.Row) -> SOWVersionRecord:
        return SOWVersionRecord(
            sow_id=row["sow_id"],
            project_id=row["project_id"],
            transcript_id=row["transcript_id"],
            version_number=row["version_number"],
            status=row["status"],
            model_used=row["model_used"],
            analysis=TranscriptAnalysisOutput.model_validate_json(row["analysis_json"]),
            feasibility=[FeasibilityItem(**f) for f in json.loads(row["feasibility_json"])],
            sow=ScopeOfWorkDoc.model_validate_json(row["sow_json"]),
            proposal=ProposalDoc.model_validate_json(row["proposal_json"]),
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            approval_notes=row["approval_notes"],
            sent_at=row["sent_at"],
            total_input_tokens=row["total_input_tokens"],
            total_output_tokens=row["total_output_tokens"],
            estimated_cost_usd=row["estimated_cost_usd"],
            latency_ms=row["latency_ms"],
            created_at=row["created_at"],
        )

    async def approve_sow(
        self, *, project_id: str, sow_id: str, approver_name: str, notes: str | None
    ) -> SOWVersionRecord | None:
        existing = await self.get_sow(sow_id)
        if existing is None or existing.project_id != project_id:
            return None
        now = utc_now_iso()
        await self.conn.execute(
            """
            UPDATE sow_versions
            SET status = CASE WHEN status = 'client_ready_sent' THEN status ELSE 'approved' END,
                approved_by = ?,
                approved_at = ?,
                approval_notes = ?
            WHERE sow_id = ?
            """,
            (approver_name, now, notes, sow_id),
        )
        await self.conn.execute(
            """
            UPDATE projects
            SET approved_baseline_sow_id = ?, updated_at = ?
            WHERE project_id = ?
            """,
            (sow_id, now, project_id),
        )
        await self.conn.commit()
        return await self.get_sow(sow_id)

    async def mark_sow_sent(self, *, project_id: str, sow_id: str) -> SOWVersionRecord | None:
        existing = await self.get_sow(sow_id)
        if existing is None or existing.project_id != project_id:
            return None
        now = utc_now_iso()
        await self.conn.execute(
            "UPDATE sow_versions SET status = 'client_ready_sent', sent_at = ? WHERE sow_id = ?",
            (now, sow_id),
        )
        await self.conn.commit()
        return await self.get_sow(sow_id)

    async def save_change_diff(
        self, *, project_id: str, report: ChangeDiffReport
    ) -> ChangeDiffReport:
        diff_id = f"dif_{uuid.uuid4().hex[:10]}"
        stored = report.model_copy(update={"diff_id": diff_id})
        now = utc_now_iso()
        await self.conn.execute(
            """
            INSERT INTO change_diffs (
                diff_id, project_id, baseline_sow_id, followup_sow_id, summary,
                added_count, modified_count, removed_count, out_of_scope_count,
                hours_delta_likely, diff_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                diff_id,
                project_id,
                stored.baseline_sow_id,
                stored.followup_sow_id or "",
                stored.summary,
                stored.added_count,
                stored.modified_count,
                stored.removed_count,
                stored.out_of_scope_count,
                stored.hours_delta_likely,
                stored.model_dump_json(),
                now,
            ),
        )
        await self.conn.commit()
        return stored

    async def get_project_detail(self, project_id: str) -> ProjectDetailResponse | None:
        project = await self.get_project_summary(project_id)
        if project is None:
            return None

        t_rows = await (
            await self.conn.execute(
                "SELECT * FROM transcripts WHERE project_id = ? ORDER BY created_at ASC, rowid ASC",
                (project_id,),
            )
        ).fetchall()
        transcripts = [
            TranscriptRecord(
                transcript_id=r["transcript_id"],
                project_id=r["project_id"],
                title=r["title"],
                meeting_type=r["meeting_type"],
                raw_text=r["raw_text"],
                chunks=[TranscriptChunk(**c) for c in json.loads(r["chunks_json"])],
                created_at=r["created_at"],
            )
            for r in t_rows
        ]

        s_rows = await (
            await self.conn.execute(
                """
                SELECT s.*, p.proposal_json
                FROM sow_versions s
                JOIN proposals p ON p.sow_id = s.sow_id
                WHERE s.project_id = ?
                ORDER BY s.version_number DESC
                """,
                (project_id,),
            )
        ).fetchall()
        sows = [self._map_sow_row(r) for r in s_rows]

        d_rows = await (
            await self.conn.execute(
                "SELECT diff_json FROM change_diffs WHERE project_id = ? ORDER BY created_at DESC, rowid DESC",
                (project_id,),
            )
        ).fetchall()
        diffs = [ChangeDiffReport.model_validate_json(r["diff_json"]) for r in d_rows]

        return ProjectDetailResponse(
            project=project,
            transcripts=transcripts,
            sows=sows,
            change_diffs=diffs,
        )
