-- MySQL 8.4; use an empty utf8mb4 database

CREATE TABLE audit (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	actor VARCHAR(80) NOT NULL, 
	action VARCHAR(100) NOT NULL, 
	detail TEXT NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
)

;


CREATE TABLE dataset_versions (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	dataset_id INTEGER NOT NULL, 
	number INTEGER NOT NULL, 
	label VARCHAR(100) NOT NULL, 
	digest VARCHAR(64) NOT NULL, 
	created_by VARCHAR(80) NOT NULL, 
	created_at DATETIME NOT NULL, 
	payload JSON NOT NULL, 
	PRIMARY KEY (id)
)

;


CREATE TABLE datasets (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	name VARCHAR(100) NOT NULL, 
	kb_id VARCHAR(80) NOT NULL, 
	description TEXT NOT NULL, 
	corpus_revision VARCHAR(200) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (name)
)

;


CREATE TABLE evaluations (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	dataset_id INTEGER NOT NULL, 
	created_by VARCHAR(80) NOT NULL, 
	created_at DATETIME NOT NULL, 
	completed_at DATETIME, 
	status VARCHAR(20) NOT NULL, 
	progress INTEGER NOT NULL, 
	snapshot JSON NOT NULL, 
	summary JSON NOT NULL, 
	PRIMARY KEY (id)
)

;


CREATE TABLE result_annotations (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	evaluation_id INTEGER NOT NULL, 
	result_id INTEGER NOT NULL, 
	category VARCHAR(40) NOT NULL, 
	note TEXT NOT NULL, 
	actor VARCHAR(80) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (result_id)
)

;


CREATE TABLE settings (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	payload JSON NOT NULL, 
	PRIMARY KEY (id)
)

;


CREATE TABLE users (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	username VARCHAR(80) NOT NULL, 
	password TEXT NOT NULL, 
	`role` VARCHAR(20) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (username)
)

;


CREATE TABLE cases (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	dataset_id INTEGER NOT NULL, 
	payload JSON NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(dataset_id) REFERENCES datasets (id)
)

;


CREATE TABLE results (
	id INTEGER NOT NULL AUTO_INCREMENT, 
	evaluation_id INTEGER NOT NULL, 
	case_id INTEGER NOT NULL, 
	payload JSON NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(evaluation_id) REFERENCES evaluations (id)
)

;
