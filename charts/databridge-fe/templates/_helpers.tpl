{{- define "databridge-fe.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "databridge-fe.tag" -}}
{{- .Values.fe.image.tag | default .Chart.AppVersion -}}
{{- end -}}

{{- define "databridge-fe.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ include "databridge-fe.tag" . | quote }}
app.kubernetes.io/part-of: databridge
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "databridge-fe.selector" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "databridge-fe.image" -}}
{{- $repo := .Values.fe.image.repository | default (printf "%s/databridge-fe" .Values.global.imageRegistry) -}}
{{- printf "%s:%s" $repo (include "databridge-fe.tag" .) -}}
{{- end -}}

{{/* Refuse to render while an environment value is still a placeholder ("TODO-..."), unless
     global.allowPlaceholders is true (scripts/lint.sh and scripts/check-ready.sh only). */}}
{{- define "databridge.noPlaceholders" -}}
{{- if and (not .Values.global.allowPlaceholders) (contains "TODO-" (toYaml .Values)) -}}
{{- fail "a value is still a TODO- placeholder: fill in the environment file (scripts/check-ready.sh lists them)" -}}
{{- end -}}
{{- end -}}
