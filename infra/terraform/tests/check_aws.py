"""Look at what Terraform really created and check the promises the README makes."""

import sys

import boto3

ENV = sys.argv[1]
NAME, PROD = f"steadypay-{ENV}", ENV == "prod"
session = boto3.Session(region_name="ap-south-1")
ec2, rds, s3, eks, ecr = (session.client(x) for x in ("ec2", "rds", "s3", "eks", "ecr"))


def check(what: str, ok: bool) -> None:
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        check.failed = True


check.failed = False

vpc = ec2.describe_vpcs(Filters=[{"Name": "tag:Name", "Values": [NAME]}])["Vpcs"][0]["VpcId"]
in_vpc = [{"Name": "vpc-id", "Values": [vpc]}]
subnets = ec2.describe_subnets(Filters=in_vpc)["Subnets"]
kind = {s["SubnetId"]: next(t["Value"] for t in s["Tags"] if t["Key"] == "Name") for s in subnets}
check(
    "nine subnets in three zones",
    len(subnets) == 9 and len({s["AvailabilityZone"] for s in subnets}) == 3,
)

for table in ec2.describe_route_tables(Filters=in_vpc)["RouteTables"]:
    names = [kind[a["SubnetId"]] for a in table["Associations"] if a.get("SubnetId")]
    outside = [r for r in table["Routes"] if r.get("DestinationCidrBlock") == "0.0.0.0/0"]
    if any("-database-" in n for n in names):
        check("database subnets have no route to the internet", not outside)
    if any("-private-" in n for n in names):
        check(f"{names[0]} goes out through NAT", bool(outside[0].get("NatGatewayId")))

nats = ec2.describe_nat_gateways(Filters=in_vpc)["NatGateways"]
check(f"{3 if PROD else 1} NAT gateway(s)", len(nats) == (3 if PROD else 1))

db = rds.describe_db_instances(DBInstanceIdentifier=NAME)["DBInstances"][0]
check("database is private and encrypted", not db["PubliclyAccessible"] and db["StorageEncrypted"])
check(f"database Multi-AZ is {PROD}", db["MultiAZ"] == PROD)
check(f"database deletion protection is {PROD}", db["DeletionProtection"] == PROD)
group = db["VpcSecurityGroups"][0]["VpcSecurityGroupId"]
rules = ec2.describe_security_groups(GroupIds=[group])["SecurityGroups"][0]["IpPermissions"]
check(
    "database accepts port 5432 from one security group and no address range",
    len(rules) == 1
    and rules[0]["FromPort"] == rules[0]["ToPort"] == 5432
    and len(rules[0]["UserIdGroupPairs"]) == 1
    and not rules[0]["IpRanges"],
)

jenkins = ec2.describe_instances(Filters=[{"Name": "tag:Name", "Values": [NAME + "-jenkins"]}])
jenkins = jenkins["Reservations"][0]["Instances"][0]
group = jenkins["SecurityGroups"][0]["GroupId"]
group = ec2.describe_security_groups(GroupIds=[group])["SecurityGroups"][0]
check(
    "Jenkins has no inbound rules and no SSH key",
    not group["IpPermissions"] and not jenkins.get("KeyName"),
)

cluster = eks.describe_cluster(name=NAME)["cluster"]
check("cluster API is not public", not cluster["resourcesVpcConfig"]["endpointPublicAccess"])
check("cluster secrets are encrypted with KMS", bool(cluster["encryptionConfig"]))

buckets = [b["Name"] for b in s3.list_buckets()["Buckets"] if b["Name"].startswith(NAME)]
check(
    "both buckets block public access",
    len(buckets) == 2
    and all(
        all(s3.get_public_access_block(Bucket=b)["PublicAccessBlockConfiguration"].values())
        for b in buckets
    ),
)
repo = ecr.describe_repositories(repositoryNames=[NAME])["repositories"][0]
check("image tags cannot be overwritten", repo["imageTagMutability"] == "IMMUTABLE")

sys.exit(check.failed)
