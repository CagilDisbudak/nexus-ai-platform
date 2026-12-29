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

{{/* Pod security for the bundled infrastructure: the image's own non-root user, given as uid and gid. */}}
{{- define "nexusai.infraSecurityContext" -}}
runAsNonRoot: true
runAsUser: {{ .uid }}
runAsGroup: {{ .gid }}
fsGroup: {{ .gid }}
seccompProfile: { type: RuntimeDefault }
{{- end }}
