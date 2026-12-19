BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT (SELECT count(*) FROM accounts) AS accounts,
       (SELECT count(*) FROM customers) AS customers,
       (SELECT count(*) FROM resources) AS resources,
       (SELECT count(*) FROM mailboxes) AS mailboxes,
       (SELECT count(*) FROM mail_drafts) AS drafts,
       (SELECT count(*) FROM inbox_messages) AS inbox,
       (SELECT count(*) FROM mail_deliveries) AS deliveries,
       (SELECT count(*) FROM assistant_jobs) AS assistant_jobs,
       delivery_paused
FROM operations_control WHERE id = 1;
SELECT status, count(*) FROM mail_deliveries GROUP BY status ORDER BY status;
SELECT status, count(*) FROM assistant_jobs GROUP BY status ORDER BY status;
COMMIT;
