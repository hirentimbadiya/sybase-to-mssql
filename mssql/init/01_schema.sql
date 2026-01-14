IF DB_ID(N'destdb') IS NULL
BEGIN
  CREATE DATABASE destdb;
END
GO

USE destdb;
GO

IF OBJECT_ID(N'dbo.items', N'U') IS NULL
BEGIN
  CREATE TABLE dbo.items (
    id            INT NOT NULL PRIMARY KEY,
    name          NVARCHAR(100) NOT NULL,
    qty           INT NOT NULL,
    last_modified DATETIME2(0) NOT NULL,
    is_deleted    BIT NOT NULL
  );

  CREATE INDEX IX_items_last_modified ON dbo.items(last_modified, id);
END
GO

IF OBJECT_ID(N'dbo.sync_state', N'U') IS NULL
BEGIN
  CREATE TABLE dbo.sync_state (
    dataset        NVARCHAR(128) NOT NULL PRIMARY KEY,
    last_ts        DATETIME2(0) NOT NULL,
    last_id        INT NOT NULL,
    updated_at_utc DATETIME2(0) NOT NULL
  );

  INSERT INTO dbo.sync_state(dataset, last_ts, last_id, updated_at_utc)
  VALUES (N'items', '1900-01-01', 0, SYSUTCDATETIME());
END
GO
