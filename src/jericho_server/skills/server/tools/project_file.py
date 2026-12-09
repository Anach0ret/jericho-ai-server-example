"""Ручка `project_file`: документы и код проекта на хосте — чтобы понять, в чём ошибка."""

from __future__ import annotations

import re

from jericho.core import Risk, Tool, ToolDescription, ToolRequest, ToolResult
from pydantic import Field

from jericho_server.skills.server.application.access import SiteData
from jericho_server.skills.server.application.redaction import secrets_masked
from jericho_server.skills.server.protocols import Host
from jericho_server.skills.server.views import PROJECT, PROJECT_DOCS_VIEW, PROJECT_FILE_VIEW, SOURCE


class ProjectFileRequest(ToolRequest):
    project: str = Field(pattern=f"^{PROJECT}$", description="Проект — папка в корне проектов хоста, как в app_logs.")
    path: str = Field(
        default="", pattern=f"^(/app/)?({SOURCE})?$",
        description="Файл: путь из трассировки («/app/payment/views.py») или от корня проекта («CLAUDE.md»). Пусто — список документов.",
    )
    line: int = Field(default=0, ge=0, le=999999, description="Строка из трассировки: покажу 20 строк до и после. 0 — начало файла.")


class ProjectFile(Tool[ProjectFileRequest]):
    """Только текст исходников и документов внутри папки проекта: путь — по образцу без «..» и скрытых файлов, обёртка
    на хосте ещё раз сверяет, что файл не ведёт наружу. Значения секретов маскируются до модели."""

    CONTAINER_ROOT = re.compile(r"^/app/")      # в контейнере сайта код лежит в /app — на хосте это backend/

    name = "project_file"
    risk = Risk.READ
    request_type = ProjectFileRequest
    description = ToolDescription(
        when="надо понять, в чём ошибка из журнала (место из трассировки), или что за сайт и как он устроен (документы).",
        does=(
            "без path — список документов проекта (*.md); с path — строки файла вокруг line (0 — начало). Код — "
            "нынешний: ошибка могла быть в старой версии и уже исправлена. Значения секретов заменены на <secret>."
        ),
        returns='{"ok": true, "project", "path", "text": строки с номерами} или {"ok": true, "project", "documents": «путь размер» по строке}.',
        refusals=(
            "invalid_parameters — путь не по образцу (скрытые файлы, «..», не текст); owner_only — спрашивает не "
            "владелец; host_error + detail — нет файла или связи с хостом."
        ),
    )

    def __init__(self, host: Host, access: SiteData, max_chars: int) -> None:
        self._host = host
        self._access = access
        self._max_chars = max_chars

    def _run(self, request: ProjectFileRequest) -> ToolResult:
        self._access.check()
        if not request.path:
            return ToolResult.success(project=request.project, documents=self._host.view(PROJECT_DOCS_VIEW, request.project)[: self._max_chars])
        path = self.CONTAINER_ROOT.sub("", request.path)
        text = self._host.view(PROJECT_FILE_VIEW, request.project, path, str(request.line))
        return ToolResult.success(project=request.project, path=path, text=secrets_masked(text)[: self._max_chars])
