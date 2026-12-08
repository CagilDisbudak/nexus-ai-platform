{{- define "nexusai.labels" -}}
app.kubernetes.io/part-of: nexusai
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{- define "nexusai.infraPod" -}}
labels:
  app.kubernetes.io/part-of: nexusai
  app.kubernetes.io/name: {{ .name }}
  nexusai/tier: infrastructure
{{- end }}
