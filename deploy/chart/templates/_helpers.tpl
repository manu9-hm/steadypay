{{- define "steadypay.labels" -}}
app.kubernetes.io/name: steadypay
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{- define "steadypay.selector" -}}
app.kubernetes.io/name: steadypay
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end }}

{{- define "steadypay.image" -}}
{{ .Values.image.repository }}:{{ required "image.tag is required" .Values.image.tag }}
{{- end }}

{{- define "steadypay.podSecurity" -}}
runAsNonRoot: true
runAsUser: 10001
runAsGroup: 10001
fsGroup: 10001
seccompProfile: { type: RuntimeDefault }
{{- end }}

{{- define "steadypay.containerSecurity" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
capabilities: { drop: [ALL] }
{{- end }}

{{- define "steadypay.env" -}}
- { name: DB_HOST, value: {{ required "database.host is required" .Values.database.host | quote }} }
- { name: DB_NAME, value: {{ .Values.database.name | quote }} }
- { name: DB_USER, value: {{ .Values.database.user | quote }} }
- { name: DB_SSLMODE, value: {{ .Values.database.sslmode | quote }} }
- { name: DB_PASSWORD_FILE, value: /secrets/db/password }
- { name: BANK_URL, value: {{ .Values.bank.url | default (printf "http://%s-bank-sim" .Release.Name) | quote }} }
- { name: BANK_TIMEOUT_SECONDS, value: {{ .Values.bank.timeoutSeconds | quote }} }
{{- end }}

{{- define "steadypay.dbVolume" -}}
- name: db-password
  secret: { secretName: {{ .Values.database.secretName }} }
{{- end }}

{{- define "steadypay.dbMount" -}}
- { name: db-password, mountPath: /secrets/db, readOnly: true }
{{- end }}

{{/* One API Deployment. Called with dict "root" $ "track" "stable|canary" "tag" "..." "env" {} */}}
{{- define "steadypay.apiDeployment" -}}
{{- $root := .root -}}
apiVersion: apps/v1
kind: Deployment
metadata:
  name: {{ $root.Release.Name }}-api{{ if eq .track "canary" }}-canary{{ end }}
  labels:
    {{- include "steadypay.labels" $root | nindent 4 }}
    app.kubernetes.io/component: api
spec:
  {{- if eq .track "canary" }}
  replicas: {{ $root.Values.canary.replicas }}
  {{- else }}
  {{- /* The autoscaler owns this number. Leaving it out would start a first install with one
         pod, and a fixed number would undo a scale-up in the middle of a busy release. */}}
  {{- $live := lookup "apps/v1" "Deployment" $root.Release.Namespace (printf "%s-api" $root.Release.Name) }}
  replicas: {{ max (int (dig "spec" "replicas" 0 $live)) (int $root.Values.autoscaling.minReplicas) }}
  {{- end }}
  revisionHistoryLimit: 5
  strategy:
    rollingUpdate: { maxUnavailable: 0, maxSurge: 1 }
  selector:
    matchLabels:
      {{- include "steadypay.selector" $root | nindent 6 }}
      app.kubernetes.io/component: api
      track: {{ .track }}
  template:
    metadata:
      labels:
        {{- include "steadypay.labels" $root | nindent 8 }}
        app.kubernetes.io/component: api
        track: {{ .track }}
        version: {{ .tag | quote }}
    spec:
      serviceAccountName: {{ $root.Release.Name }}
      automountServiceAccountToken: false
      securityContext: {{- include "steadypay.podSecurity" $root | nindent 8 }}
      # preStop (5s) + uvicorn draining (20s), with some room left
      terminationGracePeriodSeconds: 35
      topologySpreadConstraints:
        {{- range $key := list "topology.kubernetes.io/zone" "kubernetes.io/hostname" }}
        - topologyKey: {{ $key }}
          maxSkew: 1
          whenUnsatisfiable: ScheduleAnyway
          labelSelector:
            matchLabels:
              {{- include "steadypay.selector" $root | nindent 14 }}
              app.kubernetes.io/component: api
        {{- end }}
      containers:
        - name: api
          image: {{ $root.Values.image.repository }}:{{ .tag }}
          imagePullPolicy: {{ $root.Values.image.pullPolicy }}
          securityContext: {{- include "steadypay.containerSecurity" $root | nindent 12 }}
          ports:
            - { name: http, containerPort: 8080 }
            - { name: metrics, containerPort: 9000 }
          env:
            {{- include "steadypay.env" $root | nindent 12 }}
            - { name: APP_VERSION, value: {{ .tag | quote }} }
            {{- range $name, $value := .env }}
            - { name: {{ $name }}, value: {{ $value | quote }} }
            {{- end }}
          startupProbe:
            httpGet: { path: /healthz, port: http }
            periodSeconds: 2
            failureThreshold: 30
          readinessProbe:
            httpGet: { path: /readyz, port: http }
            periodSeconds: 2
            timeoutSeconds: 2
            failureThreshold: 2
          livenessProbe:
            httpGet: { path: /healthz, port: http }
            periodSeconds: 10
            timeoutSeconds: 3
            failureThreshold: 3
          lifecycle:
            # Kubernetes stops the pod and updates the Service at the same time. Waiting here
            # keeps the pod serving until no node still sends it new connections.
            preStop:
              exec: { command: [sleep, "5"] }
          resources: {{- toYaml $root.Values.api.resources | nindent 12 }}
          volumeMounts: {{- include "steadypay.dbMount" $root | nindent 12 }}
      volumes: {{- include "steadypay.dbVolume" $root | nindent 8 }}
{{- end }}
