# The two AWS roles and the test VM's settings

Account ACCOUNT, REGION. The user, the two roles, the bucket and the VM were created on 25 December 2026; the VM is stopped and its setup script has not run yet. Permissions were checked against AWS's published reference on 23 December. Signing in and taking on the role from this computer have not been tried.
`ACCOUNT`, `INSTANCE`, `BUCKET` and `REGION` stand for the real names.

These two roles cannot create anything. The user, the roles, the bucket and the VM were created once, with your sign-in.

## Role 1: `ptm-computer`, used by this computer

It can start, stop and resize one VM, run commands on that VM only, put files in the bucket's `in/` folder and read its `out/` folder. It cannot create or delete a VM, touch another VM, or change permissions.

Who may use it:
```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Principal": {"AWS": "arn:aws:iam::ACCOUNT:user/ptm-operator"}, "Action": "sts:AssumeRole"}]}
```
What it may do:
```json
{"Version": "2012-10-17", "Statement": [
  {"Sid": "StartAndStopTheVm", "Effect": "Allow", "Action": ["ec2:StartInstances", "ec2:StopInstances"],
   "Resource": "arn:aws:ec2:REGION:ACCOUNT:instance/INSTANCE"},
  {"Sid": "ResizeTheVmOnly", "Effect": "Allow", "Action": "ec2:ModifyInstanceAttribute",
   "Resource": "arn:aws:ec2:REGION:ACCOUNT:instance/INSTANCE",
   "Condition": {"StringEquals": {"ec2:Attribute": "InstanceType",
     "ec2:Attribute/InstanceType": ["c7i.xlarge", "c7i.2xlarge", "c7i.4xlarge", "c7i.8xlarge"]}}},
  {"Sid": "RunCommandsOnTheVm", "Effect": "Allow", "Action": "ssm:SendCommand",
   "Resource": ["arn:aws:ec2:REGION:ACCOUNT:instance/INSTANCE",
                "arn:aws:ssm:REGION::document/AWS-RunShellScript"]},
  {"Sid": "SeeStatus", "Effect": "Allow",
   "Action": ["ec2:DescribeInstances", "ssm:DescribeInstanceInformation", "ssm:GetCommandInvocation"],
   "Resource": "*"},
  {"Sid": "SendFiles", "Effect": "Allow", "Action": "s3:PutObject", "Resource": "arn:aws:s3:::BUCKET/in/*"},
  {"Sid": "ReadResults", "Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::BUCKET/out/*"},
  {"Sid": "TellMissingFromForbidden", "Effect": "Allow", "Action": "s3:ListBucket",
   "Resource": "arn:aws:s3:::BUCKET"}]}
```
- `SeeStatus` uses `*` because AWS offers no narrower setting for those three actions. They only read.
- Commands sent this way run as the VM's administrator. The tests themselves run as an account without rights.
- Only four sizes are allowed, 4 to 32 processors, so a mistake cannot start a larger and dearer machine. AWS lists the resize conditions but shows no example of them, so the first signed-in step is a dry run of one allowed and one refused resize.
- Without `s3:ListBucket`, S3 answers "forbidden" for a file that does not exist yet, so a command that has not started could not be told from a permission fault.

## The sign-in user: `ptm-operator`

A user is needed because the account's root user should not be used for daily work, and AWS does not let it take on a role. It signs in with `aws login` in the browser (AWS CLI 2.32 or later), with a password and a second factor that only you handle. No permanent access key is made; a sign-in lasts at most 12 hours.

It gets AWS's ready-made `SignInLocalDevelopmentAccess` policy and this one:
```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "sts:AssumeRole", "Resource": "arn:aws:iam::ACCOUNT:role/ptm-computer"}]}
```
AWS's page on `aws login` does not say whether a role can be taken on directly from such a sign-in, so that is the first thing to try once signed in.

## Role 2: `ptm-vm`, held by the VM

It can receive commands, read `in/` and write `out/`. It has no permission over any VM, including itself: it stops by shutting down its own operating system.

Who may use it:
```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Principal": {"Service": "ec2.amazonaws.com"}, "Action": "sts:AssumeRole"}]}
```
What it may do:
```json
{"Version": "2012-10-17", "Statement": [
  {"Sid": "ReceiveCommands", "Effect": "Allow",
   "Action": ["ssm:UpdateInstanceInformation",
              "ssmmessages:CreateControlChannel", "ssmmessages:CreateDataChannel",
              "ssmmessages:OpenControlChannel", "ssmmessages:OpenDataChannel",
              "ec2messages:AcknowledgeMessage", "ec2messages:DeleteMessage", "ec2messages:FailMessage",
              "ec2messages:GetEndpoint", "ec2messages:GetMessages", "ec2messages:SendReply"],
   "Resource": "*"},
  {"Sid": "ReadFiles", "Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::BUCKET/in/*"},
  {"Sid": "WriteResults", "Effect": "Allow", "Action": "s3:PutObject", "Resource": "arn:aws:s3:::BUCKET/out/*"}]}
```
- This is narrower than AWS's ready-made `AmazonSSMManagedInstanceCore`, which also lets the VM read every stored parameter in the account, passwords included.
- Tests are kept from using this role: `build_vm.sh` proves that a command cannot reach the VM's permissions.

## Settings that go with them

- **VM:** `c7i` family, Ubuntu Server 24.04 (x86-64), 30 GB encrypted gp3 disk, IMDSv2 required, shutdown behaviour set to `stop`.
- **Network:** no inbound port. A public address, because the VM must reach AWS and a private route would cost more. Outbound ports 80 and 443 while it is built, since Ubuntu's packages come over port 80 and are checked by signature; only 443 afterwards.
- **Bucket:** all public access blocked, encrypted, everything deleted after 7 days.
- **`build_vm.sh`** runs once, as root, without arguments. It holds the VM's own limits, given below.

## Limits

Set by the owner on 26 December: 1 hour and $1 per run, whichever comes first, counting every start of the same run. The machine goes off as soon as the tests end. Targets, not limits: under 5 minutes and under $0.10.

> That all starts of one run count together was added by an assistant (B33 in behaviors.md); the owner set the limit per run.

| Limit | Value | Applied by |
|---|---|---|
| Tests ended, passed or failed | Results are saved, then the VM switches itself off | The run's own wrapper on the VM (still to be written) |
| No test command running | 5 minutes | The VM's own timer, even when this computer is off or the connection is lost |
| A command that uses no processor | 10 minutes: it is stuck | The VM's own timer |
| One start | 1 hour, stopping included; on 32 processors about 42 minutes, on 64 21, on 96 14 | The VM's own timer, so that no start can pass $1 |
| All starts of a run together | 1 hour and $1 | This computer refuses a start with too little left and gives the VM only the time that remains (written, not audited yet) |
| One stuck test | The limit measured for that test | The test run itself |

- The VM's own timer reads the number of processors at every check, so the limit follows a resize.
- The $50 budget only sends emails, and its figures are refreshed 8 to 12 hours apart. The VM's own timer is the real protection.
- The disk costs about $2.40 a month even while the VM is stopped.

## If AWS grants fewer than 32 processors

Only running machines count against the quota. Prices are for Linux in the chosen region. The quota is 16 since 25 December. The gains are estimates from recorded runs, not measured on AWS.

| Quota | Size | Price per hour | Use |
|---|---|---|---|
| 5 | `c7i.xlarge`, 4 | $0.18 | Build the VM and run the first small trial. Real passes stay here. |
| 8 to 15 | `c7i.2xlarge`, 8 | $0.36 | Same as above: a real pass would be slower than here. |
| 16 to 31 (today) | `c7i.4xlarge`, 16 | $0.71 | About as fast as here. Worth it only to keep this computer free. |
| 32 or more | `c7i.8xlarge`, 32 | $1.43 | Estimated against 16: about 45% less time for the identity run and 38% for WC2, and almost nothing for the launcher and the small runs. |

- AWS counts threads: 32 processors are 16 physical cores. The real gain must be measured before a larger quota is worth asking for.
- Sizes above the granted quota are left out of the list the code tries. A quota refusal at start must be treated like a lack of capacity; that belongs to the AWS part, still to write.
- The account is on the paid plan.

## Sources

- Permissions and conditions: https://servicereference.us-east-1.amazonaws.com/v1/ec2/ec2.json and https://servicereference.us-east-1.amazonaws.com/v1/ssm/ssm.json
- The ready-made policy: https://docs.aws.amazon.com/aws-managed-policy/latest/reference/AmazonSSMManagedInstanceCore.html
- Agent connections: https://docs.aws.amazon.com/systems-manager/latest/userguide/setup-create-vpc.html
- Agent on Ubuntu: https://docs.aws.amazon.com/systems-manager/latest/userguide/agent-install-ubuntu-64-snap.html
- Missing file or forbidden: https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html
- Shutdown behaviour: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/Using_ChangingInstanceInitiatedShutdownBehavior.html
- Sign-in: https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sign-in.html
- Quota: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-on-demand-instances.html
- Sizes: https://docs.aws.amazon.com/ec2/latest/instancetypes/co.html
- Prices, from third-party listings, to confirm in the console: https://www.doit.com/compute/spot/REGION/c7i.xlarge and https://instances.vantage.sh/aws/ec2/c7i.8xlarge?region=REGION; public address: https://aws.amazon.com/vpc/pricing/
- Budget refresh: https://docs.aws.amazon.com/cost-management/latest/userguide/bcm-lite-use-budget.html
- Free plan: https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html
- Run times: this computer's run records, read with `limits.py`
