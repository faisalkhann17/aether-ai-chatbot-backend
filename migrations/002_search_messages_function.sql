-- ============================================================
-- Migration: 002_search_messages_function.sql
-- AI Chatbot Platform — Full-text message search RPC
-- ============================================================
--
-- conversation_service.py calls this function via `db.rpc("search_messages", ...)`
-- to support "search conversations by content" (not just by title). It scans
-- a user's own messages using the `search_vector` TSVECTOR column added in
-- migration 001 and returns the distinct conversation IDs that contain a
-- match, ranked by relevance.
--
-- Without this migration, search still works for titles (handled directly
-- in conversation_service.py) — message-content search degrades gracefully
-- to a no-op rather than failing the whole request. Apply this migration to
-- enable full title + content search as specified in the assignment.

CREATE OR REPLACE FUNCTION public.search_messages(p_user_id UUID, p_query TEXT)
RETURNS TABLE (
    conversation_id UUID,
    message_id      UUID,
    snippet         TEXT,
    rank            REAL
)
LANGUAGE plpgsql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
BEGIN
    RETURN QUERY
    SELECT
        m.conversation_id,
        m.id AS message_id,
        ts_headline(
            'english',
            m.content,
            plainto_tsquery('english', p_query),
            'MaxFragments=1, MaxWords=20, MinWords=5'
        ) AS snippet,
        ts_rank(m.search_vector, plainto_tsquery('english', p_query)) AS rank
    FROM public.messages m
    INNER JOIN public.conversations c ON c.id = m.conversation_id
    WHERE
        c.user_id = p_user_id
        AND m.search_vector @@ plainto_tsquery('english', p_query)
    ORDER BY rank DESC, m.created_at DESC
    LIMIT 200;
END;
$$;

-- SECURITY DEFINER functions run with the privileges of the function owner
-- rather than the caller, which is what lets this function bypass RLS to
-- scan all matching rows efficiently — the p_user_id filter inside the
-- function body is what keeps results scoped to the calling user, since
-- this is only ever invoked by the backend via the trusted service-role
-- client (never exposed directly to anon/authenticated roles below).
REVOKE ALL ON FUNCTION public.search_messages(UUID, TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.search_messages(UUID, TEXT) TO service_role;
