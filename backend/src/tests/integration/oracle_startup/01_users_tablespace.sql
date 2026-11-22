-- Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
-- SPDX-License-Identifier: Apache-2.0
--
-- The test container's Oracle (docker-compose.test.yml): Oracle's lite image has no USERS
-- tablespace in FREEPDB1, which a database account's quota names. The image runs every
-- script in /opt/oracle/scripts/startup on each start, as SYSDBA, so this one does nothing
-- once the tablespace exists.
ALTER SESSION SET CONTAINER = FREEPDB1;
DECLARE
  found NUMBER;
BEGIN
  SELECT COUNT(*) INTO found FROM dba_tablespaces WHERE tablespace_name = 'USERS';
  IF found = 0 THEN
    EXECUTE IMMEDIATE q'[CREATE TABLESPACE users DATAFILE '/opt/oracle/oradata/FREE/FREEPDB1/users01.dbf'
                         SIZE 100M AUTOEXTEND ON NEXT 50M]';
    EXECUTE IMMEDIATE 'ALTER DATABASE DEFAULT TABLESPACE users';
  END IF;
END;
/
