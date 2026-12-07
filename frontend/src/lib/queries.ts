// React Query hooks: one place for cache keys and invalidation.
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, isApiError, type EmailDraft, type MatchFilters, type OutreachPatch, type ProfileFacts } from "@/lib/api";

export const keys = {
  profile: ["profile"] as const,
  matches: (filters: MatchFilters = {}) => ["matches", filters] as const,
  allMatches: ["matches"] as const,
  founder: (id: number) => ["founder", id] as const,
  outreach: ["outreach"] as const,
  drafts: ["drafts"] as const, // generator output (claims, faithfulness) by outreach id
};

/** The saved profile, or null when this session has none yet. */
export function useProfile() {
  return useQuery({
    queryKey: keys.profile,
    queryFn: async () => {
      try {
        return await api.getProfile();
      } catch (e) {
        if (isApiError(e, 404)) return null;
        throw e;
      }
    },
  });
}

export function useMatches(filters: MatchFilters = {}) {
  return useQuery({
    queryKey: keys.matches(filters),
    queryFn: () => api.matches(filters),
    placeholderData: keepPreviousData,
  });
}

export function useFounder(id: number | null) {
  return useQuery({
    queryKey: keys.founder(id ?? 0),
    queryFn: () => api.founder(id!),
    enabled: id !== null,
  });
}

export function useOutreach() {
  return useQuery({ queryKey: keys.outreach, queryFn: () => api.outreach() });
}

/** Drafts returned by /emails/generate in this browser, keyed by outreach id (kept for the session). */
const DRAFTS_KEY = "proofr.drafts";
function loadDrafts(): Record<number, EmailDraft> {
  try {
    return JSON.parse(sessionStorage.getItem(DRAFTS_KEY) ?? "{}") as Record<number, EmailDraft>;
  } catch {
    return {};
  }
}

export function useDrafts() {
  return useQuery({ queryKey: keys.drafts, queryFn: loadDrafts, staleTime: Infinity });
}

export function useSaveProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (facts: ProfileFacts) => api.putProfile(facts),
    onSuccess: (facts) => {
      qc.setQueryData(keys.profile, facts);
      void qc.invalidateQueries({ queryKey: keys.allMatches });
    },
  });
}

export function useGenerateEmails() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (founderIds: number[]) => api.generateEmails(founderIds),
    onSuccess: (drafts) => {
      const all = { ...loadDrafts() };
      for (const d of drafts) all[d.outreach_id] = d;
      try {
        sessionStorage.setItem(DRAFTS_KEY, JSON.stringify(all));
      } catch {
        /* storage full or blocked: the cache below still works for this page */
      }
      qc.setQueryData(keys.drafts, all);
      void qc.invalidateQueries({ queryKey: keys.outreach });
    },
  });
}

export function usePatchOutreach() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: OutreachPatch) => api.patchOutreach(patch),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.outreach }),
  });
}

export function clearDrafts() {
  try {
    sessionStorage.removeItem(DRAFTS_KEY);
  } catch {
    /* ignore */
  }
}
