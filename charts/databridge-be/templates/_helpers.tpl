{{- define "databridge-be.fullname" -}}
{{- if contains .Chart.Name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name .Chart.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}

{{- define "databridge-be.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ include "databridge-be.tag" . | quote }}
app.kubernetes.io/part-of: databridge
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "databridge-be.selector" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "databridge-be.tag" -}}
{{- .Values.be.image.tag | default .Chart.AppVersion -}}
{{- end -}}

{{- define "databridge-be.image" -}}
{{- $repo := .Values.be.image.repository | default (printf "%s/databridge-be" .Values.global.imageRegistry) -}}
{{- printf "%s:%s" $repo (include "databridge-be.tag" .) -}}
{{- end -}}

{{/* Host names Django accepts: the public host, the Service names (the jobs engine calls the internal API by
     Service name) and localhost (the kubelet probes send Host: localhost). */}}
{{- define "databridge-be.allowedHosts" -}}
{{- $name := include "databridge-be.fullname" . -}}
{{- $hosts := list $name (printf "%s.%s" $name .Release.Namespace) (printf "%s.%s.svc" $name .Release.Namespace) (printf "%s.%s.svc.cluster.local" $name .Release.Namespace) "localhost" "127.0.0.1" -}}
{{- if .Values.global.hostname }}{{ $hosts = prepend $hosts .Values.global.hostname }}{{ end -}}
{{- join "," (concat $hosts .Values.be.extraAllowedHosts) -}}
{{- end -}}

{{/* Environment shared by the API pods and the release Job. Secrets come in through envFrom. */}}
{{- define "databridge-be.env" -}}
{{- $cfg := .Values.be.config -}}
{{- if not (hasKey $cfg "DJANGO_ALLOWED_HOSTS") }}
- name: DJANGO_ALLOWED_HOSTS
  value: {{ include "databridge-be.allowedHosts" . | quote }}
{{- end }}
{{- if and (not (hasKey $cfg "DJANGO_CSRF_TRUSTED_ORIGINS")) .Values.global.hostname }}
- name: DJANGO_CSRF_TRUSTED_ORIGINS
  value: {{ printf "https://%s" .Values.global.hostname | quote }}
{{- end }}
{{- if not (hasKey $cfg "AIRFLOW_API_URL") }}
- name: AIRFLOW_API_URL
  value: {{ printf "http://%s-api-server:%v" .Values.be.airflowReleaseName .Values.be.airflowApiPort | quote }}
{{- end }}
- name: PYTHONDONTWRITEBYTECODE
  value: "1"
{{- range $k, $v := $cfg }}
{{- if ne (toString $v) "" }}
- name: {{ $k }}
  value: {{ $v | toString | quote }}
{{- end }}
{{- end }}
{{- end -}}

{{- define "databridge-be.pullSecrets" -}}
{{- with .Values.global.imagePullSecrets }}
imagePullSecrets:
{{ toYaml . }}
{{- end }}
{{- end -}}

{{/* Refuse to render while an environment value is still a placeholder ("TODO-..."), unless
     global.allowPlaceholders is true (scripts/lint.sh and scripts/check-ready.sh only). */}}
{{- define "databridge.noPlaceholders" -}}
{{- if and (not .Values.global.allowPlaceholders) (contains "TODO-" (toYaml .Values)) -}}
{{- fail "a value is still a TODO- placeholder: fill in the environment file (scripts/check-ready.sh lists them)" -}}
{{- end -}}
{{- end -}}
