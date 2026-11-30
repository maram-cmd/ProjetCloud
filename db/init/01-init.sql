-- Executed automatically ONLY when the data volume is empty (first start),
-- in the database named by MARIADB_DATABASE.
CREATE TABLE IF NOT EXISTS students (
  id         INT AUTO_INCREMENT PRIMARY KEY,
  name       VARCHAR(100) NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO students (name) VALUES ('Initial seed row');
