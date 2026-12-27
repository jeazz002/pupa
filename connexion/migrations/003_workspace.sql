CREATE TABLE lessons (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 tutor_id bigint NOT NULL, student_id bigint NOT NULL,
 FOREIGN KEY (tutor_id,student_id) REFERENCES tutor_students,
 subject text NOT NULL, date date NOT NULL, time time NOT NULL,
 duration_minutes integer NOT NULL DEFAULT 60 CHECK(duration_minutes BETWEEN 15 AND 240),
 status text NOT NULL DEFAULT 'scheduled' CHECK(status IN ('scheduled','cancelled'))
);
CREATE TABLE homeworks (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, lesson_id integer NOT NULL REFERENCES lessons,
 title text NOT NULL, description text NOT NULL, deadline timestamptz NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), request_key text, request_hash text,
 CONSTRAINT uq_homeworks_request_key UNIQUE(request_key)
);
CREATE TABLE submissions (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, homework_id integer NOT NULL REFERENCES homeworks,
 answer_text text NOT NULL, status text NOT NULL DEFAULT 'submitted', teacher_comment text,
 submitted_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE messages (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, tutor_id bigint NOT NULL, student_id bigint NOT NULL,
 FOREIGN KEY (tutor_id,student_id) REFERENCES tutor_students,
 sender_id bigint NOT NULL CHECK(sender_id IN (tutor_id,student_id)), text text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX ON messages(tutor_id,student_id,id);
CREATE INDEX ON lessons(tutor_id,date);
CREATE INDEX ON lessons(student_id,date);
CREATE INDEX ON homeworks(lesson_id);
CREATE INDEX ON submissions(homework_id);
GRANT SELECT,INSERT,UPDATE,DELETE ON lessons,homeworks TO tutor_app;
GRANT SELECT,INSERT,UPDATE ON submissions TO tutor_app;
GRANT SELECT,INSERT ON messages TO tutor_app;
GRANT USAGE ON SEQUENCE lessons_id_seq, homeworks_id_seq, submissions_id_seq, messages_id_seq TO tutor_app;
