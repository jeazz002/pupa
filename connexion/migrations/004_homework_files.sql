CREATE TABLE homework_files (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 homework_id integer REFERENCES homeworks ON DELETE CASCADE,
 submission_id integer REFERENCES submissions ON DELETE CASCADE,
 kind text NOT NULL CHECK (kind IN ('task','answer','review')),
 name text NOT NULL,
 content bytea NOT NULL,
 CHECK ((kind='task' AND homework_id IS NOT NULL AND submission_id IS NULL)
 OR (kind IN ('answer','review') AND submission_id IS NOT NULL AND homework_id IS NULL))
);
CREATE INDEX ON homework_files(homework_id);
CREATE INDEX ON homework_files(submission_id);
GRANT SELECT, INSERT, DELETE ON homework_files TO tutor_app;
GRANT USAGE ON SEQUENCE homework_files_id_seq TO tutor_app;
