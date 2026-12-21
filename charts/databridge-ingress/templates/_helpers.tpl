{{- define "databridge-ingress.labels" -}}
app.kubernetes.io/name: {{ .Chart.Name }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/part-of: databridge
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version }}
{{- end -}}

{{- define "databridge-ingress.check" -}}
{{- if not (has .Values.route.mode (list "ingress" "istio" "none")) -}}
{{- fail (printf "route.mode must be ingress, istio or none (got %q)" .Values.route.mode) -}}
{{- end -}}
{{- if and .Values.route.tls.enabled (not .Values.global.hostname) -}}
{{- fail "global.hostname is required when route.tls.enabled" -}}
{{- end -}}
{{- end -}}

{{/* The host to route: global.hostname, or every host when it is empty (local tests). */}}
{{- define "databridge-ingress.host" -}}
{{- .Values.global.hostname | default "*" -}}
{{- end -}}

{{/* Refuse to render while an environment value is still a placeholder ("TODO-..."), unless
     global.allowPlaceholders is true (scripts/lint.sh and scripts/check-ready.sh only). */}}
{{- define "databridge.noPlaceholders" -}}
{{- if and (not .Values.global.allowPlaceholders) (contains "TODO-" (toYaml .Values)) -}}
{{- fail "a value is still a TODO- placeholder: fill in the environment file (scripts/check-ready.sh lists them)" -}}
{{- end -}}
{{- end -}}
