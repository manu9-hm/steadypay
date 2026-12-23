#!/usr/bin/env bash
# Build a real Jenkins server on this machine, twice, and ask it to check our Jenkinsfile.
# Changes the machine it runs on, so it is meant for a throwaway CI runner.
set -Eeuo pipefail
[[ ${CI:-} == true ]] || { echo "refusing to run outside CI"; exit 1; }
cd "$(dirname "$0")/.."
trap 'sudo journalctl -u jenkins --no-pager | grep -vE "^\s+at " | tail -60' ERR

sed 's/hosts: jenkins/hosts: all/' jenkins.yml >ci-playbook.yml
play() { sudo env "PATH=$PATH" ansible-playbook -i 'localhost,' -c local ci-playbook.yml -e @tests/ci.vars.yml; }

play
echo "--- the second run must change nothing"
play | tee /tmp/second-run.log
grep -qE 'changed=0 .*failed=0' /tmp/second-run.log

url=http://127.0.0.1:8080
login=(--silent --fail --user admin:ci-only-password --cookie-jar /tmp/jar --cookie /tmp/jar)
crumb=$(curl "${login[@]}" "$url/crumbIssuer/api/json" |
  python3 -c 'import json,sys; c=json.load(sys.stdin); print(c["crumbRequestField"]+": "+c["crumb"])')

echo "--- Jenkins has the job, and refuses strangers"
curl "${login[@]}" "$url/job/steadypay/api/json" >/dev/null
[[ $(curl -s -o /dev/null -w '%{http_code}' "$url/job/steadypay/") == 403 ]]

echo "--- Jenkins accepts the Jenkinsfile"
curl "${login[@]}" -H "$crumb" -F "jenkinsfile=<../../Jenkinsfile" \
  "$url/pipeline-model-converter/validate" | tee /tmp/validate.log
grep -q 'successfully validated' /tmp/validate.log
