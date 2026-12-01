# Copyright 2026, EOX (https://eox.at) and Versioneer (https://versioneer.at)
# SPDX-License-Identifier: Apache-2.0

from datetime import datetime, timezone

from crossplane.function import resource
from crossplane.function.proto.v1 import run_function_pb2 as fnv1

from composition.helpers import rollover_suffixes, to_dict


def compose(req: fnv1.RunFunctionRequest, rsp: fnv1.RunFunctionResponse):
    xr = to_dict(req.observed.composite.resource)
    context = to_dict(req.context)
    time_key = "storages.versioneer.at/credential-time"
    generations_key = "storages.versioneer.at/credential-generations"
    timestamp = context.get(time_key) or datetime.now(timezone.utc).isoformat()
    suffixes = context.get(generations_key) or rollover_suffixes(
        xr.get("spec") or {}, datetime.fromisoformat(timestamp)
    )
    rsp.context.MergeFrom(
        resource.dict_to_struct({time_key: timestamp, generations_key: suffixes})
    )
