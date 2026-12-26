#!/usr/bin/env python3
"""Render the Kubernetes objects for Prometheus, Grafana and Alertmanager.

The source of truth stays in infra/monitoring so Compose and Kubernetes use the
same dashboard, scrape config and alert rules. Run this after editing them.
"""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
MONITORING = ROOT / "infra" / "monitoring"
OUTPUT = ROOT / "infra" / "k8s" / "monitoring.yaml"


def read(relative: str) -> str:
    return (MONITORING / relative).read_text(encoding="utf-8")


class BlockDumper(yaml.SafeDumper):
    pass


def represent_string(dumper, data):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


BlockDumper.add_representer(str, represent_string)


def labels(name: str, component: str) -> dict:
    return {
        "app.kubernetes.io/name": name,
        "app.kubernetes.io/component": component,
        "app.kubernetes.io/part-of": "karvan",
    }


def config_map(name: str, files: dict[str, str]) -> dict:
    return {
        "apiVersion": "v1",
        "kind": "ConfigMap",
        "metadata": {"name": name, "labels": labels(name, "monitoring-config")},
        "data": files,
    }


def service(name: str, port: int, target: str) -> dict:
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": name, "labels": labels(name, "monitoring")},
        "spec": {
            "type": "ClusterIP",
            "selector": {"app.kubernetes.io/name": name},
            "ports": [
                {"name": "http", "port": port, "targetPort": target, "protocol": "TCP"}
            ],
        },
    }


def probe(path: str, port: str = "http") -> dict:
    return {
        "httpGet": {"path": path, "port": port},
        "periodSeconds": 10,
        "timeoutSeconds": 3,
        "failureThreshold": 3,
    }


def deployment(
    name: str,
    *,
    image: str,
    component: str,
    args: list[str],
    port: int,
    port_name: str = "http",
    env: list[dict] | None = None,
    volume_mounts: list[dict] | None = None,
    volumes: list[dict] | None = None,
    run_as: int | None = None,
    resources: dict | None = None,
    readiness: str | None = None,
    liveness: str | None = None,
    strategy: str | None = None,
) -> dict:
    container: dict = {
        "name": name,
        "image": image,
        "imagePullPolicy": "IfNotPresent",
        "args": args,
        "ports": [{"name": port_name, "containerPort": port}],
        "resources": resources
        or {
            "requests": {"cpu": "50m", "memory": "128Mi"},
            "limits": {"cpu": "500m", "memory": "512Mi"},
        },
    }
    if env:
        container["env"] = env
    if volume_mounts:
        container["volumeMounts"] = volume_mounts
    if readiness:
        container["readinessProbe"] = probe(readiness, port_name)
    if liveness:
        container["livenessProbe"] = probe(liveness, port_name)
    container["securityContext"] = {
        "allowPrivilegeEscalation": False,
        "capabilities": {"drop": ["ALL"]},
    }
    pod_spec: dict = {"containers": [container]}
    if run_as is not None:
        pod_spec["securityContext"] = {
            "runAsNonRoot": True,
            "runAsUser": run_as,
            "runAsGroup": run_as,
            "fsGroup": run_as,
            "seccompProfile": {"type": "RuntimeDefault"},
        }
    if volumes:
        pod_spec["volumes"] = volumes
    spec: dict = {
        "replicas": 1,
        "revisionHistoryLimit": 2,
        "selector": {"matchLabels": {"app.kubernetes.io/name": name}},
        "template": {"metadata": {"labels": labels(name, component)}, "spec": pod_spec},
    }
    if strategy:
        spec["strategy"] = {"type": strategy}
    return {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name, "labels": labels(name, "monitoring")},
        "spec": spec,
    }


def build() -> list[dict]:
    objects: list[dict] = []
    objects.append(
        config_map(
            "karvan-prometheus-config",
            {
                "prometheus.yml": read("prometheus-k8s.yml"),
                "alerts.yml": read("alerts.yml"),
            },
        )
    )
    objects.append(
        config_map(
            "karvan-alertmanager-config",
            {"alertmanager.yml": read("alertmanager.yml")},
        )
    )
    objects.append(
        config_map(
            "karvan-grafana-datasources",
            {"prometheus.yml": read("grafana/provisioning/datasources/prometheus.yml")},
        )
    )
    objects.append(
        config_map(
            "karvan-grafana-dashboard-provider",
            {"karvan.yml": read("grafana/provisioning/dashboards/karvan.yml")},
        )
    )
    objects.append(
        config_map(
            "karvan-grafana-dashboard",
            {"karvan-overview.json": read("grafana/dashboards/karvan-overview.json")},
        )
    )

    objects.append(
        deployment(
            "prometheus",
            image="prom/prometheus:v2.55.1",
            component="monitoring",
            args=[
                "--config.file=/etc/prometheus/prometheus.yml",
                "--storage.tsdb.path=/prometheus",
                "--web.enable-lifecycle",
            ],
            port=9090,
            volume_mounts=[
                {"name": "config", "mountPath": "/etc/prometheus", "readOnly": True},
                {"name": "data", "mountPath": "/prometheus"},
            ],
            volumes=[
                {"name": "config", "configMap": {"name": "karvan-prometheus-config"}},
                {"name": "data", "persistentVolumeClaim": {"claimName": "prometheus-data"}},
            ],
            run_as=65534,
            readiness="/-/ready",
            liveness="/-/healthy",
            resources={
                "requests": {"cpu": "100m", "memory": "256Mi"},
                "limits": {"cpu": "500m", "memory": "512Mi"},
            },
            strategy="Recreate",
        )
    )
    objects.append(
        {
            "apiVersion": "v1",
            "kind": "PersistentVolumeClaim",
            "metadata": {"name": "prometheus-data", "labels": labels("prometheus", "monitoring")},
            "spec": {
                "accessModes": ["ReadWriteOnce"],
                "resources": {"requests": {"storage": "1Gi"}},
            },
        }
    )
    objects.append(service("prometheus", 9090, "http"))

    objects.append(
        deployment(
            "alertmanager",
            image="prom/alertmanager:v0.27.0",
            component="monitoring",
            args=[
                "--config.file=/etc/alertmanager/alertmanager.yml",
                "--storage.path=/alertmanager",
            ],
            port=9093,
            volume_mounts=[
                {"name": "config", "mountPath": "/etc/alertmanager", "readOnly": True},
                {"name": "data", "mountPath": "/alertmanager"},
            ],
            volumes=[
                {"name": "config", "configMap": {"name": "karvan-alertmanager-config"}},
                {"name": "data", "emptyDir": {}},
            ],
            run_as=65534,
            readiness="/-/ready",
            liveness="/-/healthy",
            resources={
                "requests": {"cpu": "25m", "memory": "64Mi"},
                "limits": {"cpu": "100m", "memory": "128Mi"},
            },
        )
    )
    objects.append(service("alertmanager", 9093, "http"))

    grafana_env = [
        {"name": "GF_SECURITY_ADMIN_USER", "value": "admin"},
        {
            "name": "GF_SECURITY_ADMIN_PASSWORD",
            "valueFrom": {
                "secretKeyRef": {"name": "karvan-secrets", "key": "GRAFANA_PASSWORD"}
            },
        },
        {"name": "GF_USERS_ALLOW_SIGN_UP", "value": "false"},
        {"name": "GF_USERS_DEFAULT_THEME", "value": "dark"},
        {"name": "GF_AUTH_ANONYMOUS_ENABLED", "value": "true"},
        {"name": "GF_AUTH_ANONYMOUS_ORG_ROLE", "value": "Viewer"},
        {"name": "GF_ANALYTICS_REPORTING_ENABLED", "value": "false"},
        {"name": "GF_ANALYTICS_CHECK_FOR_UPDATES", "value": "false"},
        {"name": "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES", "value": "false"},
    ]
    objects.append(
        deployment(
            "grafana",
            image="grafana/grafana:11.4.0",
            component="monitoring",
            args=[],
            port=3000,
            env=grafana_env,
            volume_mounts=[
                {"name": "data", "mountPath": "/var/lib/grafana"},
                {
                    "name": "datasources",
                    "mountPath": "/etc/grafana/provisioning/datasources",
                    "readOnly": True,
                },
                {
                    "name": "dashboard-provider",
                    "mountPath": "/etc/grafana/provisioning/dashboards",
                    "readOnly": True,
                },
                {
                    "name": "dashboards",
                    "mountPath": "/var/lib/grafana/dashboards",
                    "readOnly": True,
                },
            ],
            volumes=[
                {"name": "data", "emptyDir": {}},
                {
                    "name": "datasources",
                    "configMap": {"name": "karvan-grafana-datasources"},
                },
                {
                    "name": "dashboard-provider",
                    "configMap": {"name": "karvan-grafana-dashboard-provider"},
                },
                {"name": "dashboards", "configMap": {"name": "karvan-grafana-dashboard"}},
            ],
            run_as=472,
            readiness="/api/health",
            liveness="/api/health",
            resources={
                "requests": {"cpu": "100m", "memory": "192Mi"},
                "limits": {"cpu": "500m", "memory": "512Mi"},
            },
        )
    )
    objects.append(service("grafana", 3000, "http"))
    return objects


def main() -> None:
    objects = build()
    documents = []
    for item in objects:
        documents.append(
            yaml.dump(
                item,
                Dumper=BlockDumper,
                sort_keys=False,
                allow_unicode=True,
                default_flow_style=False,
                width=100,
            ).rstrip()
        )
    body = "\n---\n".join(documents) + "\n"
    header = (
        "# Generated by scripts/render_monitoring_manifests.py from infra/monitoring.\n"
        "# Edit the sources in infra/monitoring and re-run the script.\n"
    )
    OUTPUT.write_text(header + body, encoding="utf-8", newline="\n")
    print(f"wrote {OUTPUT.relative_to(ROOT)} with {len(objects)} objects")


if __name__ == "__main__":
    main()
