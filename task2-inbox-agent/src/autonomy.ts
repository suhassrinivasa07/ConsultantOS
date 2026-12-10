import {
  EmailCategory,
  HIGH_RISK_CATEGORIES,
  RiskLevel,
} from "./schemas.js";

export interface CategoryAutonomyState {
  category: EmailCategory;
  isHighRisk: boolean;
  consecutiveUneditedApprovals: number;
  totalApprovals: number;
  totalEdits: number;
  totalFlags: number;
  autonomyUnlocked: boolean;
  unlockedAt: string | null;
  revokedAt: string | null;
  revocationReason: string | null;
  updatedAt: string;
}

export interface AutoSendEligibility {
  eligible: boolean;
  reason: string;
}

const HIGH_RISK_SET: ReadonlySet<string> = new Set(HIGH_RISK_CATEGORIES);

export function isHighRiskCategory(category: EmailCategory): boolean {
  return HIGH_RISK_SET.has(category);
}

/**
 * Evaluate whether an email draft is permitted to auto-send without human review.
 * High-risk categories, high/critical risks, and KB abstentions NEVER auto-send.
 */
export function evaluateAutoSendEligibility(
  state: CategoryAutonomyState,
  riskLevel: RiskLevel,
  kbAbstained: boolean,
  threshold: number = 20
): AutoSendEligibility {
  if (isHighRiskCategory(state.category)) {
    return {
      eligible: false,
      reason: `High-risk category '${state.category}' is permanently blocked from autonomous sending.`,
    };
  }
  if (riskLevel === "high" || riskLevel === "critical") {
    return {
      eligible: false,
      reason: `Email risk level '${riskLevel}' requires mandatory human review.`,
    };
  }
  if (kbAbstained) {
    return {
      eligible: false,
      reason: "Knowledge Brain abstained; unverified drafts cannot auto-send.",
    };
  }
  if (!state.autonomyUnlocked || state.consecutiveUneditedApprovals < threshold) {
    return {
      eligible: false,
      reason: `Category '${state.category}' is at ${state.consecutiveUneditedApprovals}/${threshold} consecutive unedited approvals.`,
    };
  }
  return {
    eligible: true,
    reason: `Category '${state.category}' unlocked (${state.consecutiveUneditedApprovals}/${threshold} consecutive unedited approvals) and grounded.`,
  };
}

export type AutonomyTransitionEvent =
  | { type: "unedited_approve" }
  | { type: "edited_approve"; reason?: string }
  | { type: "rejected"; reason?: string }
  | { type: "flagged"; reason: string }
  | { type: "manual_revoke"; reason: string };

/**
 * Pure state-transition reducer for the 20-Consecutive-Unedited-Approval Rule.
 */
export function transitionAutonomyState(
  current: CategoryAutonomyState,
  event: AutonomyTransitionEvent,
  nowIso: string,
  threshold: number = 20
): CategoryAutonomyState {
  const highRisk = isHighRiskCategory(current.category);

  switch (event.type) {
    case "unedited_approve": {
      const nextStreak = current.consecutiveUneditedApprovals + 1;
      const shouldUnlock = !highRisk && nextStreak >= threshold;
      const newlyUnlocked = shouldUnlock && !current.autonomyUnlocked;
      return {
        ...current,
        isHighRisk: highRisk,
        consecutiveUneditedApprovals: nextStreak,
        totalApprovals: current.totalApprovals + 1,
        autonomyUnlocked: highRisk ? false : current.autonomyUnlocked || shouldUnlock,
        unlockedAt: newlyUnlocked ? nowIso : current.unlockedAt,
        revocationReason: newlyUnlocked ? null : current.revocationReason,
        updatedAt: nowIso,
      };
    }

    case "edited_approve": {
      const wasUnlocked = current.autonomyUnlocked;
      return {
        ...current,
        isHighRisk: highRisk,
        consecutiveUneditedApprovals: 0,
        totalApprovals: current.totalApprovals + 1,
        totalEdits: current.totalEdits + 1,
        autonomyUnlocked: false,
        revokedAt: wasUnlocked ? nowIso : current.revokedAt,
        revocationReason: wasUnlocked
          ? event.reason ?? "Streak broken by human edit after unlock; autonomy revoked."
          : current.revocationReason,
        updatedAt: nowIso,
      };
    }

    case "rejected": {
      const wasUnlocked = current.autonomyUnlocked;
      return {
        ...current,
        isHighRisk: highRisk,
        consecutiveUneditedApprovals: 0,
        autonomyUnlocked: false,
        revokedAt: wasUnlocked ? nowIso : current.revokedAt,
        revocationReason: wasUnlocked
          ? event.reason ?? "Draft rejected by human reviewer; autonomy revoked."
          : current.revocationReason,
        updatedAt: nowIso,
      };
    }

    case "flagged": {
      const wasUnlocked = current.autonomyUnlocked;
      return {
        ...current,
        isHighRisk: highRisk,
        consecutiveUneditedApprovals: 0,
        totalFlags: current.totalFlags + 1,
        autonomyUnlocked: false,
        revokedAt: wasUnlocked ? nowIso : current.revokedAt,
        revocationReason: `Quality flag triggered revocation: ${event.reason}`,
        updatedAt: nowIso,
      };
    }

    case "manual_revoke": {
      return {
        ...current,
        isHighRisk: highRisk,
        consecutiveUneditedApprovals: 0,
        autonomyUnlocked: false,
        revokedAt: nowIso,
        revocationReason: event.reason,
        updatedAt: nowIso,
      };
    }
  }
}
