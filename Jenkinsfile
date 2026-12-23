// Staging: every commit on main is tested, built, scanned and released behind a canary.
// Production: runs by hand with the tag of an image that already ran in staging. That same
// image is copied over, never rebuilt, and a person approves before it goes out.
// Each environment has its own Jenkins; Ansible sets DEPLOY_ENV and the names used below.
pipeline {
  agent any

  options {
    timestamps()
    disableConcurrentBuilds()   // two releases at once would each see the other's canary
    timeout(time: 1, unit: 'HOURS')
    buildDiscarder(logRotator(numToKeepStr: '50'))
  }

  parameters {
    string(name: 'PROMOTE_TAG', defaultValue: '', description: 'Production only: image tag to release')
  }

  environment {
    KUBECONFIG = "${WORKSPACE}/.kubeconfig"
    TAG = "${params.PROMOTE_TAG ?: env.GIT_COMMIT.take(12)}"
  }

  stages {
    stage('Check') {
      when { environment name: 'DEPLOY_ENV', value: 'staging' }
      parallel {
        stage('App tests') {
          steps { sh 'scripts/test_app.sh' }
          post { always { junit 'app/results.xml' } }
        }
        stage('Chart, alerts, scripts') {
          steps {
            sh '''
              python3 -m venv .check
              .check/bin/pip install --quiet pytest ruff
              PATH="$PWD/.check/bin:$PATH" scripts/check.sh
            '''
          }
        }
      }
    }

    stage('Build and scan') {
      when { environment name: 'DEPLOY_ENV', value: 'staging' }
      steps {
        sh 'docker build --pull -t "$IMAGE_REPOSITORY:$TAG" app'
        // Only holes that already have a fix: nobody can act on the others today
        sh 'trivy image --exit-code 1 --ignore-unfixed --severity HIGH,CRITICAL "$IMAGE_REPOSITORY:$TAG"'
      }
    }

    stage('Fetch the image tested in staging') {
      when { environment name: 'DEPLOY_ENV', value: 'prod' }
      steps {
        sh '''
          [ -n "$PROMOTE_TAG" ] || { echo "PROMOTE_TAG is required in production"; exit 1; }
          aws ecr get-login-password | docker login --username AWS --password-stdin "${STAGING_REPOSITORY%%/*}"
          docker pull "$STAGING_REPOSITORY:$TAG"
          docker tag "$STAGING_REPOSITORY:$TAG" "$IMAGE_REPOSITORY:$TAG"
        '''
      }
    }

    stage('Push') {
      steps {
        sh '''
          aws ecr get-login-password | docker login --username AWS --password-stdin "${IMAGE_REPOSITORY%%/*}"
          # Tags cannot be overwritten, so a rebuilt commit keeps the image it already has
          docker manifest inspect "$IMAGE_REPOSITORY:$TAG" >/dev/null 2>&1 || docker push "$IMAGE_REPOSITORY:$TAG"
        '''
      }
    }

    stage('Approve') {
      when { environment name: 'DEPLOY_ENV', value: 'prod' }
      steps { input message: "Release ${env.TAG} to production?", ok: 'Release' }
    }

    stage('Release') {
      steps {
        sh '''
          aws eks update-kubeconfig --name "$CLUSTER_NAME" >/dev/null
          kubectl -n monitoring port-forward svc/monitoring-prometheus 19090:9090 >/dev/null &
          forward=$!
          trap 'kill $forward' EXIT

          # Staging has no customers, so the release script sends its own traffic there
          if [ "$DEPLOY_ENV" = staging ]; then
            host=$(kubectl -n steadypay get svc steadypay-api -o jsonpath='{.status.loadBalancer.ingress[0].hostname}' 2>/dev/null || true)
            [ -z "$host" ] || export LOAD_URL="http://$host"
          fi

          PROMETHEUS_URL=http://127.0.0.1:19090 CANARY_SECONDS=300 \
            scripts/deploy.sh "$TAG" "deploy/values/$DEPLOY_ENV.yaml" \
              --set-string "image.repository=$IMAGE_REPOSITORY" \
              --set-string "database.host=$DATABASE_HOST" \
              --set-string "database.externalSecret.remoteKey=$DATABASE_SECRET_ARN"
        '''
      }
    }
  }

  post {
    always { sh 'rm -f "$KUBECONFIG"; docker image rm "$IMAGE_REPOSITORY:$TAG" || true' }
    success { echo "Released ${env.TAG} to ${env.DEPLOY_ENV}" }
  }
}
