#  Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
#  SPDX-License-Identifier: Apache-2.0

"""An id longer than DynamoDB lets a key be names nothing stored. Security Agent's penetration test (2026-11-20)
sent such ids to "scan now" and to a connection's update, and DynamoDB's refusal of the request came back as a
500; each is now answered as an id that isn't there. Against DynamoDB Local, which refuses those keys as DynamoDB
does."""

import pytest

pytestmark = pytest.mark.integration


def test_a_registration_id_longer_than_a_partition_key_names_none(scan_targets_table):
    from adam.schema_provider import scan_targets
    assert scan_targets.get("t" * 2049) is None
    assert scan_targets.get("t" * 2048) is None   # as long as a key can be, and not stored


def test_a_connection_id_longer_than_a_sort_key_names_none(registry):
    from adam.data_source_provider import connection_registry
    with pytest.raises(connection_registry.ConnectionNotFound):
        connection_registry.get_connection("sub-alice", "c" * 1025)
    with pytest.raises(connection_registry.ConnectionNotFound):
        connection_registry.get_connection("sub-alice", "c" * 1024)
