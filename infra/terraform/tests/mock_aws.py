"""moto, plus the three EKS APIs it does not have yet: add-ons, access entries, pod identity.

The additions only remember what they were given and hand it back.
"""

import json
import re
import sys
import uuid

from moto.backends import get_backend
from moto.server import DomainDispatcherApplication, create_backend_app
from werkzeug.serving import run_simple
from werkzeug.wrappers import Request, Response

ACCOUNT, REGION = "123456789012", "ap-south-1"
PATH = re.compile(
    r"^/clusters/(?P<cluster>[^/]+)/(?P<kind>addons|access-entries|pod-identity-associations)"
    r"(?:/(?P<id>.+))?$"
)
# kind: (field that identifies an item, key the item is wrapped in)
KINDS = {
    "addons": ("addonName", "addon"),
    "access-entries": ("principalArn", "accessEntry"),
    "pod-identity-associations": ("associationId", "association"),
}


class MockAWS:
    def __init__(self):
        self.moto = DomainDispatcherApplication(create_backend_app)
        self.items: dict[tuple, dict] = {}
        self.security_groups: dict[str, str] = {}

    def __call__(self, environ, start_response):
        request = Request(environ)
        if match := PATH.match(request.path):
            return self.extra_eks(request, **match.groupdict())(environ, start_response)
        if request.method == "GET" and re.match(r"^/clusters/[^/]+$", request.path):
            response = Response.from_app(self.moto, environ, buffered=True)
            body = json.loads(response.get_data())
            if "cluster" in body:
                self.add_security_group(body["cluster"])
            return Response(json.dumps(body), response.status, mimetype="application/json")(
                environ, start_response
            )
        return self.moto(environ, start_response)

    def add_security_group(self, cluster: dict) -> None:
        """EKS creates a security group for each cluster. moto does not."""
        name, vpc_config = cluster["name"], cluster["resourcesVpcConfig"]
        if name not in self.security_groups:
            ec2 = get_backend("ec2")[ACCOUNT][REGION]
            vpc = ec2.get_subnet(vpc_config["subnetIds"][0]).vpc_id
            group = ec2.create_security_group(
                name=f"eks-cluster-sg-{name}", description="EKS", vpc_id=vpc
            )
            self.security_groups[name] = group.id
        vpc_config["clusterSecurityGroupId"] = self.security_groups[name]

    def extra_eks(self, request, cluster, kind, id):
        id_field, wrapper = KINDS[kind]
        if request.method == "POST" and id is None:
            item = {"clusterName": cluster, "status": "ACTIVE", "tags": {}, **request.get_json()}
            item.setdefault("associationId", "a-" + uuid.uuid4().hex[:17])
            item["associationArn"] = f"arn:aws:eks:{REGION}:{ACCOUNT}:podidentity/{cluster}"
            item["addonArn"] = f"arn:aws:eks:{REGION}:{ACCOUNT}:addon/{cluster}"
            item.setdefault("addonVersion", "v1.0.0-mock")
            item.setdefault("type", "STANDARD")
            self.items[cluster, kind, item[id_field]] = item
        elif (cluster, kind, id) not in self.items:
            error = json.dumps({"message": f"mock has no {request.method} {request.path}"})
            headers = {"X-Amzn-ErrorType": "ResourceNotFoundException"}
            return Response(error, 404, headers, mimetype="application/json")
        else:
            item = self.items[cluster, kind, id]
        return Response(json.dumps({wrapper: item}), mimetype="application/json")


if __name__ == "__main__":
    run_simple("127.0.0.1", int(sys.argv[1]), MockAWS(), threaded=True)
