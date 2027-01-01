CREATE TABLE users (
  id serial PRIMARY KEY,
  email text UNIQUE NOT NULL
);

CREATE TABLE consents (
  id serial PRIMARY KEY,
  user_id integer NOT NULL REFERENCES users (id),
  purpose text NOT NULL,
  policy_version text NOT NULL,
  granted_at timestamptz NOT NULL DEFAULT now()
);
