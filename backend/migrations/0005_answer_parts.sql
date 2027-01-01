-- T9. Founder decision of 31 December 2026, for building and testing: a reply
-- block may also be an exclusion, an uncertainty, a disclosure or a notice,
-- each stored as itself, so a reloaded answer reads as it was first shown.
-- See schema.md "T9 additions". Widens one check; no row, grant or policy
-- changes.
ALTER TABLE family.reply_block DROP CONSTRAINT reply_block_block_type_check;
ALTER TABLE family.reply_block
    ADD CONSTRAINT reply_block_block_type_check
        CHECK (block_type IN ('action', 'caution', 'explanation', 'question', 'acknowledgement',
                              'example', 'script', 'safety', 'exclusion', 'uncertainty',
                              'disclosure', 'notice'));
