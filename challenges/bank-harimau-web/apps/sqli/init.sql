CREATE DATABASE IF NOT EXISTS meridian;
USE meridian;

CREATE TABLE IF NOT EXISTS employees (
    id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) NOT NULL,
    password VARCHAR(100) NOT NULL,
    full_name VARCHAR(100),
    role VARCHAR(50)
);

CREATE TABLE IF NOT EXISTS internal_memos (
    id INT AUTO_INCREMENT PRIMARY KEY,
    subject VARCHAR(200),
    content TEXT,
    classification VARCHAR(20),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO employees (username, password, full_name, role) VALUES
('demo1', 'dummy-pass-1', 'Alex Morgan', 'Coordinator'),
('demo2', 'dummy-pass-2', 'Jordan Lee', 'Analyst'),
('demo3', 'dummy-pass-3', 'Taylor Reed', 'Support'),
('demo4', 'dummy-pass-4', 'Casey Patel', 'Operations');

INSERT INTO internal_memos (subject, content, classification) VALUES
('Quarterly Review', 'The quarterly review meeting is scheduled for next week.', 'INTERNAL'),
('Parking Notice', 'Parking level B will be closed for maintenance this weekend.', 'INTERNAL'),
('Lunch Menu', 'The cafeteria menu has been updated for the month.', 'INTERNAL'),
('Training Reminder', 'Please complete the mandatory workplace training module.', 'INTERNAL');
