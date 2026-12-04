
CREATE TABLE app_setting (
	key VARCHAR(50) NOT NULL,
	value JSONB NOT NULL,
	PRIMARY KEY (key)
)

;


CREATE TABLE canonical_place (
	source_key VARCHAR(300) NOT NULL,
	name VARCHAR(300) NOT NULL,
	categories JSONB NOT NULL,
	fields JSONB NOT NULL,
	point geometry(POINT,4326) NOT NULL,
	overrides JSONB NOT NULL,
	revision INTEGER NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (source_key)
)

;


CREATE TABLE project (
	name VARCHAR(200) NOT NULL,
	city VARCHAR(200) NOT NULL,
	territory geometry(MULTIPOLYGON,4326) NOT NULL,
	territory_geojson JSONB NOT NULL,
	analysis_crs INTEGER NOT NULL,
	categories JSONB NOT NULL,
	view JSONB NOT NULL,
	revision INTEGER NOT NULL,
	archived BOOLEAN NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id)
)

;


CREATE TABLE source (
	id VARCHAR(40) NOT NULL,
	name VARCHAR(200) NOT NULL,
	passport JSONB NOT NULL,
	PRIMARY KEY (id)
)

;


CREATE TABLE adapter_config (
	source_id VARCHAR(40) NOT NULL,
	version INTEGER NOT NULL,
	fields JSONB NOT NULL,
	enabled BOOLEAN NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(source_id) REFERENCES source (id)
)

;


CREATE TABLE analysis_run (
	project_id VARCHAR(36) NOT NULL,
	manifest JSONB NOT NULL,
	result JSONB NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(project_id) REFERENCES project (id)
)

;


CREATE TABLE dataset_version (
	project_id VARCHAR(36) NOT NULL,
	source_id VARCHAR(40) NOT NULL,
	status VARCHAR(30) NOT NULL,
	active BOOLEAN NOT NULL,
	manifest JSONB NOT NULL,
	coverage geometry(MULTIPOLYGON,4326) NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(project_id) REFERENCES project (id),
	FOREIGN KEY(source_id) REFERENCES source (id)
)

;


CREATE TABLE decision (
	candidate_id VARCHAR(36) NOT NULL,
	project_id VARCHAR(36) NOT NULL,
	state VARCHAR(30) NOT NULL,
	comment VARCHAR(5000) NOT NULL,
	analysis_id VARCHAR(36),
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(project_id) REFERENCES project (id)
)

;


CREATE TABLE job_run (
	request_key VARCHAR(200) NOT NULL,
	fingerprint VARCHAR(64) NOT NULL,
	kind VARCHAR(30) NOT NULL,
	project_id VARCHAR(36),
	config JSONB NOT NULL,
	queue_id INTEGER,
	state VARCHAR(30) NOT NULL,
	progress INTEGER NOT NULL,
	counts JSONB NOT NULL,
	cancel_requested BOOLEAN NOT NULL,
	last_error JSONB,
	result JSONB NOT NULL,
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (request_key),
	FOREIGN KEY(project_id) REFERENCES project (id)
)

;


CREATE TABLE premises (
	project_id VARCHAR(36) NOT NULL,
	fields JSONB NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(project_id) REFERENCES project (id)
)

;


CREATE TABLE candidate (
	project_id VARCHAR(36) NOT NULL,
	external_id VARCHAR(250) NOT NULL,
	kind VARCHAR(20) NOT NULL,
	name VARCHAR(250) NOT NULL,
	address VARCHAR(500),
	point geometry(POINT,4326) NOT NULL,
	lon FLOAT NOT NULL,
	lat FLOAT NOT NULL,
	entrance JSONB,
	premises_id VARCHAR(36),
	properties JSONB NOT NULL,
	status VARCHAR(30) NOT NULL,
	revision INTEGER NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (project_id, external_id),
	FOREIGN KEY(project_id) REFERENCES project (id),
	FOREIGN KEY(premises_id) REFERENCES premises (id)
)

;


CREATE TABLE job_checkpoint (
	job_id VARCHAR(36) NOT NULL,
	step VARCHAR(50) NOT NULL,
	value JSONB NOT NULL,
	PRIMARY KEY (job_id, step),
	FOREIGN KEY(job_id) REFERENCES job_run (id)
)

;


CREATE TABLE report_snapshot (
	analysis_id VARCHAR(36) NOT NULL,
	files JSONB NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(analysis_id) REFERENCES analysis_run (id)
)

;


CREATE TABLE source_observation (
	dataset_id VARCHAR(36) NOT NULL,
	source_id VARCHAR(40) NOT NULL,
	external_id VARCHAR(250) NOT NULL,
	fields JSONB NOT NULL,
	payload_hash VARCHAR(64) NOT NULL,
	point geometry(POINT,4326) NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (dataset_id, external_id),
	FOREIGN KEY(dataset_id) REFERENCES dataset_version (id),
	FOREIGN KEY(source_id) REFERENCES source (id)
)

;


CREATE TABLE zone (
	analysis_id VARCHAR(36) NOT NULL,
	candidate_id VARCHAR(36),
	kind VARCHAR(30) NOT NULL,
	geometry geometry(MULTIPOLYGON,4326) NOT NULL,
	parameters JSONB NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(analysis_id) REFERENCES analysis_run (id)
)

;


CREATE TABLE field_choice (
	place_id VARCHAR(36) NOT NULL,
	observation_id VARCHAR(36),
	fields JSONB NOT NULL,
	rule VARCHAR(50) NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(place_id) REFERENCES canonical_place (id),
	FOREIGN KEY(observation_id) REFERENCES source_observation (id)
)

;


CREATE TABLE field_observation (
	candidate_id VARCHAR(36) NOT NULL,
	fields JSONB NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	FOREIGN KEY(candidate_id) REFERENCES candidate (id)
)

;


CREATE TABLE own_place (
	candidate_id VARCHAR(36) NOT NULL,
	valid_from VARCHAR(30),
	valid_to VARCHAR(30),
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (candidate_id),
	FOREIGN KEY(candidate_id) REFERENCES candidate (id)
)

;


CREATE TABLE place_link (
	place_id VARCHAR(36) NOT NULL,
	observation_id VARCHAR(36) NOT NULL,
	dataset_id VARCHAR(36) NOT NULL,
	id VARCHAR(36) NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE NOT NULL,
	PRIMARY KEY (id),
	UNIQUE (observation_id),
	FOREIGN KEY(place_id) REFERENCES canonical_place (id),
	FOREIGN KEY(observation_id) REFERENCES source_observation (id),
	FOREIGN KEY(dataset_id) REFERENCES dataset_version (id)
)

;

CREATE INDEX idx_canonical_place_point ON canonical_place USING gist (point);

CREATE INDEX idx_project_territory ON project USING gist (territory);

CREATE INDEX idx_dataset_version_coverage ON dataset_version USING gist (coverage);

CREATE INDEX idx_candidate_point ON candidate USING gist (point);

CREATE INDEX idx_source_observation_point ON source_observation USING gist (point);

CREATE INDEX idx_zone_geometry ON zone USING gist (geometry);