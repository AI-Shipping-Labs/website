"""Reviewed production topology protected by the release helper."""


WEB_HEALTHCHECK = {
    "test": [
        "CMD",
        "python",
        "-c",
        'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/ping", timeout=2).read()',
    ],
    "interval": "10s",
    "timeout": "5s",
    "retries": 30,
    "start_period": "120s",
}
WORKER_HEALTHCHECK = {
    "test": [
        "CMD",
        "/app/.venv/bin/python",
        "-c",
        'import os,socket; os.environ.setdefault("DJANGO_SETTINGS_MODULE","website.settings"); '
        "import django; django.setup(); from django_q.status import Stat; from django.utils "
        "import timezone; assert any(s.host == socket.gethostname() and s.status in "
        '("Idle", "Working") and (timezone.now()-s.timestamp).total_seconds() < 10 '
        "for s in Stat.get_all())",
    ],
    "interval": "30s",
    "timeout": "15s",
    "retries": 5,
    "start_period": "120s",
}
SOURCE_ENVIRONMENT = {
    "web": {
        "DEBUG": "0",
        "RUN_MIGRATIONS": "true",
        "SERVING_BOOT_SMOKE_CHECK_ENABLED": "false",
        "GUNICORN_WORKERS": "2",
        "GUNICORN_THREADS": "4",
    },
    "worker": {
        "DEBUG": "0",
        "RUN_MIGRATIONS": "false",
        "SERVING_BOOT_SMOKE_CHECK_ENABLED": "false",
        "BOOT_MODE": "worker",
        "Q_WORKERS": "2",
    },
    "dev-web": {
        "DEBUG": "0",
        "AISL_DATABASE_NAME": "aisl_dev",
        "DATABASE_URL": "${DATABASE_URL}",
        "RUN_MIGRATIONS": "true",
        "SERVING_BOOT_SMOKE_CHECK_ENABLED": "false",
        "GUNICORN_WORKERS": "1",
        "GUNICORN_THREADS": "2",
    },
}
SOURCE_ROLE_RESOURCE_LIMITS = {
    "web": {"cpus": 2, "mem_limit": "2g", "pids_limit": 256},
    "worker": {"cpus": 2, "mem_limit": "2g", "pids_limit": 256},
    "dev-web": {"cpus": 1, "mem_limit": "2g", "pids_limit": 128},
}
WORKER_STOP_GRACE_PERIOD = "330s"
WEB_APPLICATION_CONTRACT = {
    "base_directory": "/",
    "fqdn": (
        "https://aishippinglabs.com,https://www.aishippinglabs.com,"
        "https://prod.aishippinglabs.com,"
        "http://aisl-staging.169.58.124.141.sslip.io"
    ),
    "build_pack": "dockerimage",
    "docker_registry_image_name": "ghcr.io/ai-shipping-labs/website",
    "health_check_enabled": True,
    "health_check_type": "cmd",
    # The docker healthcheck stays cheap: one local /ping probe, no 8099
    # follower request. The Traefik active health check on port 8099 keeps
    # gating the public route (custom_labels below). These are the saved
    # Coolify values the running release was created with (2026-12-07):
    # ``python -S`` skips site-packages (the probe is stdlib-only) and the
    # probe runs every 30 seconds. The rolling reconciler accepts this form.
    "health_check_command": "python -S /opt/coolify-healthcheck.py",
    "health_check_path": "/ping",
    "health_check_port": "8000",
    "health_check_host": "localhost",
    "health_check_method": "GET",
    "health_check_return_code": 200,
    "health_check_scheme": "http",
    "health_check_response_text": None,
    "health_check_interval": 30,
    "health_check_timeout": 3,
    "health_check_retries": 60,
    "health_check_start_period": 45,
    "custom_docker_run_options": (
        '--pids-limit 512 --entrypoint "python /opt/rolling-launch.py"'
    ),
    "limits_cpus": "4",
    "limits_memory": "3g",
    "ports_mappings": None,
    "ports_exposes": "8000",
    "redirect": "both",
}
WEB_ENVIRONMENT = {
    "BOOT_MODE": "web",
    "DEBUG": "0",
    "RUN_MIGRATIONS": "false",
    "ROLLING_APP_URL": "http://127.0.0.1:8000/ping",
    "GUNICORN_WORKERS": "2",
    "GUNICORN_THREADS": "4",
}

WEB_RUNTIME_FIELDS = (
    "additional_servers_count",
    "base_directory",
    "build_command",
    "build_pack",
    "compose_parsing_version",
    "custom_docker_run_options",
    "custom_labels",
    "custom_network_aliases",
    "custom_nginx_configuration",
    "destination_id",
    "destination_type",
    "docker_compose",
    "docker_compose_custom_build_command",
    "docker_compose_custom_start_command",
    "docker_compose_domains",
    "docker_compose_location",
    "docker_compose_raw",
    "docker_registry_image_name",
    "dockerfile",
    "dockerfile_location",
    "dockerfile_target_build",
    "environment_id",
    "fqdn",
    "health_check_command",
    "health_check_enabled",
    "health_check_host",
    "health_check_interval",
    "health_check_method",
    "health_check_path",
    "health_check_port",
    "health_check_response_text",
    "health_check_retries",
    "health_check_return_code",
    "health_check_scheme",
    "health_check_start_period",
    "health_check_timeout",
    "health_check_type",
    "http_basic_auth_password",
    "http_basic_auth_username",
    "install_command",
    "is_http_basic_auth_enabled",
    "limits_cpu_shares",
    "limits_cpus",
    "limits_cpuset",
    "limits_memory",
    "limits_memory_reservation",
    "limits_memory_swap",
    "limits_memory_swappiness",
    "max_restart_count",
    "noindex_domains",
    "ports_exposes",
    "ports_mappings",
    "post_deployment_command",
    "post_deployment_command_container",
    "pre_deployment_command",
    "pre_deployment_command_container",
    "preview_url_template",
    "publish_directory",
    "redirect",
    "source_id",
    "source_type",
    "start_command",
    "static_image",
    "swarm_placement_constraints",
    "swarm_replicas",
    "watch_paths",
)
