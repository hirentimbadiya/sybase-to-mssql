use srcdb
go

/* Drop triggers if they exist */
if exists (select 1 from sysobjects where name = 'trg_items_ins' and type = 'TR')
begin
  drop trigger dbo.trg_items_ins
end
go

if exists (select 1 from sysobjects where name = 'trg_items_upd' and type = 'TR')
begin
  drop trigger dbo.trg_items_upd
end
go

/* Drop table if it exists */
if exists (select 1 from sysobjects where name = 'items' and type = 'U')
begin
  drop table dbo.items
end
go

create table dbo.items (
  id            int identity not null,
  name          varchar(100) not null,
  qty           int not null,
  last_modified datetime null,
  is_deleted    tinyint null,
  constraint pk_items primary key (id)
)
go

/* INSERT trigger: populate last_modified + is_deleted */
create trigger dbo.trg_items_ins
on dbo.items
for insert
as
begin
  update dbo.items
     set last_modified = getdate(),
         is_deleted    = isnull(is_deleted, 0)
   where id in (select id from inserted)
end
go

/* UPDATE trigger: bump last_modified (and normalize is_deleted if null) */
create trigger dbo.trg_items_upd
on dbo.items
for update
as
begin
  update dbo.items
     set last_modified = getdate(),
         is_deleted    = isnull(is_deleted, 0)
   where id in (select id from inserted)
end
go
