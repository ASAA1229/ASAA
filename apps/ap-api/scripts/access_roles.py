"""Print the access roles and their permissions as JSON, for creating or updating the roles of the same name at the identity provider.
Reads code only: no database, network or secrets."""
import json

from asaa_identity.access_roles import ACCESS_ROLES, OWNER_ONLY

if __name__ == "__main__":
    print(json.dumps({"roles": [{"name": r.provider_role, "description": r.description, "permissions": sorted(r.permissions)} for r in ACCESS_ROLES.values()],
                      "owner_only": sorted(OWNER_ONLY)}, indent=2))
