-- Single Source of Truth schema for UCR Workshop Real-time Q&A Platform (MVP1)
-- Normalized relational schema (1NF+, zero JSON columns)
-- Shared by both app/database/db.py and standalone manage_db.py

CREATE TABLE IF NOT EXISTS question_sets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY,
    question_set_id TEXT NOT NULL,
    order_index INTEGER NOT NULL,
    -- 'scene' = a scene step: the big screen shows scene_url (a page from the scenario team), phones show
    -- "watch the big screen". It has no choices and takes no answers. {group} in scene_url becomes the session's group.
    type TEXT NOT NULL CHECK (type IN ('single_choice', 'multi_select', 'free_text', 'scene')),
    text TEXT NOT NULL,
    image_path TEXT,
    -- NULL = main question the host steps through; otherwise a follow-up shown only to
    -- participants whose answer to this parent includes one of its trigger choices.
    -- Older databases get this column from schema_migrate.py.
    parent_question_id TEXT REFERENCES questions(id),
    scene_url TEXT,
    -- Hazard levels: a main question can point at the earlier question it is compared with (the previous level).
    -- A follow-up with only_if_changed = 1 is shown only to participants whose answer differs from their
    -- answer to that earlier question ("why did you move?"). Older databases get both from schema_migrate.py.
    compare_with_question_id TEXT REFERENCES questions(id),
    only_if_changed INTEGER NOT NULL DEFAULT 0 CHECK (only_if_changed IN (0, 1)),
    -- The other way round: shown only to participants whose answer is the same as before ("why did you stay?").
    only_if_same INTEGER NOT NULL DEFAULT 0 CHECK (only_if_same IN (0, 1)),
    UNIQUE (question_set_id, order_index),
    FOREIGN KEY (question_set_id) REFERENCES question_sets(id)
);

CREATE TABLE IF NOT EXISTS choices (
    question_id TEXT NOT NULL,
    id TEXT NOT NULL,
    order_index INTEGER NOT NULL CHECK (order_index BETWEEN 1 AND 9),
    label TEXT NOT NULL,
    image_path TEXT,
    PRIMARY KEY (question_id, id),
    UNIQUE (question_id, order_index),
    FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
);

-- Which parent choices reveal a follow-up question (one row per trigger choice).
-- The choice FK is deferred so replacing a parent's choices with the same ids inside one transaction works.
CREATE TABLE IF NOT EXISTS follow_up_triggers (
    question_id TEXT NOT NULL,
    parent_question_id TEXT NOT NULL,
    choice_id TEXT NOT NULL,
    PRIMARY KEY (question_id, choice_id),
    FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE,
    FOREIGN KEY (parent_question_id, choice_id) REFERENCES choices(question_id, id) DEFERRABLE INITIALLY DEFERRED
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    question_set_id TEXT NOT NULL,
    title TEXT NOT NULL,
    -- Which audience this session runs for; NULL for practice sessions.
    group_code TEXT CHECK (group_code IN ('lf', 'krt', 'agency')),
    status TEXT NOT NULL CHECK (status IN ('LOBBY', 'IN_PROGRESS', 'ENDED')),
    current_question_id TEXT,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (question_set_id) REFERENCES question_sets(id),
    FOREIGN KEY (current_question_id) REFERENCES questions(id)
);

CREATE TABLE IF NOT EXISTS session_locked_questions (
    session_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    locked_at TEXT NOT NULL,
    PRIMARY KEY (session_id, question_id),
    FOREIGN KEY (session_id) REFERENCES sessions(id) ON DELETE CASCADE,
    FOREIGN KEY (question_id) REFERENCES questions(id)
);

CREATE TABLE IF NOT EXISTS participants (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    age INTEGER NOT NULL CHECK (age > 0 AND age < 120),
    created_at TEXT NOT NULL,
    -- What the participant asked to be called; NULL for people who joined before it was asked.
    nickname TEXT,
    -- Which preset character the phone shows for this participant; NULL = picked from the id on the phone.
    avatar TEXT,
    FOREIGN KEY (session_id) REFERENCES sessions(id)
);

CREATE TABLE IF NOT EXISTS responses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    participant_id TEXT NOT NULL,
    question_id TEXT NOT NULL,
    answer_text TEXT,
    updated_at TEXT NOT NULL,
    -- For the model export: when the answer was first given, the first choice picked, and how many times
    -- the choices or text were changed afterwards. Older databases get these from schema_migrate.py
    -- (blank for answers given before).
    created_at TEXT,
    first_choice_id TEXT,
    edit_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE (session_id, participant_id, question_id),
    UNIQUE (id, question_id),
    FOREIGN KEY (session_id) REFERENCES sessions(id),
    FOREIGN KEY (participant_id) REFERENCES participants(id),
    FOREIGN KEY (question_id) REFERENCES questions(id)
);

CREATE TABLE IF NOT EXISTS response_choices (
    response_id INTEGER NOT NULL,
    question_id TEXT NOT NULL,
    choice_id TEXT NOT NULL,
    PRIMARY KEY (response_id, choice_id),
    FOREIGN KEY (response_id, question_id) REFERENCES responses(id, question_id) ON DELETE CASCADE,
    FOREIGN KEY (question_id, choice_id) REFERENCES choices(question_id, id)
);

-- What people said in the circle, typed by the note-taker on the host panel and tagged with a factor.
-- question_id is the step on screen when the note was written (a question or a scene step); phase is
-- 'revealed' when that question was locked, 'answering' while open, 'scene' on a scene step.
CREATE TABLE IF NOT EXISTS discussion_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    question_id TEXT,
    phase TEXT NOT NULL,
    tag TEXT NOT NULL,
    text TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (session_id) REFERENCES sessions(id),
    FOREIGN KEY (question_id) REFERENCES questions(id)
);
