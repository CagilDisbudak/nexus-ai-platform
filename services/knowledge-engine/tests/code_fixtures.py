"""Small inline repositories in each supported language, and helpers that pack them into archives."""

from __future__ import annotations

import io
import tarfile
import zipfile

PYTHON_REPO: dict[str, str] = {
    "bank/manage.py": (
        "import os\nimport sys\n\n\ndef main():\n    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'bank.settings')\n"
        "    return sys.argv\n\n\nif __name__ == '__main__':\n    main()\n"
    ),
    "bank/bank/__init__.py": "",
    "bank/bank/settings.py": "DEBUG = False\nROOT_URLCONF = 'bank.urls'\n",
    "bank/bank/urls.py": (
        "from django.urls import include, path\n\n"
        "urlpatterns = [path('api/', include('accounts.urls'))]\n"
    ),
    "bank/accounts/__init__.py": "",
    "bank/accounts/models.py": (
        "from django.db import models\n\n\n"
        "class Account(models.Model):\n"
        "    owner = models.CharField(max_length=100)\n"
        "    daily_limit = models.DecimalField(max_digits=12, decimal_places=2)\n\n"
        "    def __str__(self):\n        return self.owner\n\n\n"
        "class Transaction(models.Model):\n"
        "    account = models.ForeignKey(Account, on_delete=models.CASCADE)\n"
        "    amount = models.DecimalField(max_digits=12, decimal_places=2)\n"
    ),
    "bank/accounts/services.py": (
        "from decimal import Decimal\n\nfrom .models import Account, Transaction\n\n\n"
        "def remaining_limit(account: Account) -> Decimal:\n"
        "    return account.daily_limit - spent_today(account)\n\n\n"
        "def spent_today(account):\n    return sum(t.amount for t in Transaction.objects.filter(account=account))\n\n\n"
        "def update_daily_limit(account: Account, new_limit):\n"
        "    if new_limit <= 0:\n        raise ValueError('limit must be positive')\n"
        "    account.daily_limit = new_limit\n    return account\n\n\n"
        "def legacy_export():\n    return 'unused'\n\n\n"
        "class LimitPolicy:\n"
        "    def check(self, account, amount):\n        return amount <= self.limit_for(account)\n\n"
        "    def limit_for(self, account):\n        return remaining_limit(account)\n"
    ),
    "bank/accounts/views.py": (
        "from rest_framework import viewsets\n"
        "from rest_framework.decorators import action, api_view\n"
        "from rest_framework.response import Response\n\n"
        "from . import services\nfrom .models import Account\n\n\n"
        "class AccountViewSet(viewsets.ReadOnlyModelViewSet):\n"
        "    queryset = Account.objects.all()\n\n"
        "    @action(detail=True, methods=['patch'], url_path='daily-limit')\n"
        "    def daily_limit(self, request, pk=None):\n"
        "        account = services.update_daily_limit(self.get_object(), request.data['limit'])\n"
        "        return Response({'limit': str(account.daily_limit)})\n\n\n"
        "@api_view(['GET'])\ndef health(request):\n"
        "    policy = services.LimitPolicy()\n    return Response({'ok': policy.check(None, 0)})\n"
    ),
    "bank/accounts/urls.py": (
        "from django.urls import include, path\nfrom rest_framework.routers import DefaultRouter\n\n"
        "from . import views\n\nrouter = DefaultRouter()\n"
        "router.register(r'accounts', views.AccountViewSet)\n\n"
        "urlpatterns = [path('', include(router.urls)), path('health/', views.health)]\n"
    ),
    "bank/accounts/tests/__init__.py": "",
    "bank/accounts/tests/test_services.py": (
        "import pytest\n\nfrom accounts.services import update_daily_limit\n\n\n"
        "def test_rejects_non_positive_limit():\n"
        "    with pytest.raises(ValueError):\n        update_daily_limit(object(), 0)\n\n\n"
        "def test_patch_endpoint(client):\n    client.patch('/api/accounts/1/daily-limit/')\n\n\n"
        "class TestPolicy:\n    def test_policy(self):\n        assert True\n"
    ),
    "bank/requirements.txt": "Django==5.2.20\ndjangorestframework==3.18.3\npytest==9.2.0  # tests\n",
    "bank/README.md": "# Bank\n\nThe daily limit is configured per account.\n",
    "bank/broken.py": "def fine():\n    return 1\n\ndef broken(:\n    pass\n",
}

FLASK_FASTAPI_REPO: dict[str, str] = {
    "svc/app.py": (
        "from flask import Blueprint, Flask\n\napp = Flask(__name__)\n"
        "bp = Blueprint('api', __name__, url_prefix='/api')\n\n\n"
        "@app.route('/ping', methods=['GET', 'POST'])\ndef ping():\n    return 'pong'\n\n\n"
        "@bp.get('/items/<int:item_id>')\ndef item(item_id):\n    return str(item_id)\n"
    ),
    "svc/api.py": (
        "from fastapi import APIRouter, FastAPI\nfrom sqlalchemy.orm import DeclarativeBase, Mapped, relationship\n\n"
        "app = FastAPI()\nrouter = APIRouter(prefix='/v1')\n\n\n"
        "class Base(DeclarativeBase):\n    pass\n\n\n"
        "class Order(Base):\n    __tablename__ = 'orders'\n"
        "    lines: Mapped[list['Line']] = relationship(back_populates='order')\n\n\n"
        "class Line(Base):\n    __tablename__ = 'lines'\n\n\n"
        "@router.delete('/orders/{order_id}')\nasync def delete_order(order_id: int):\n    return order_id\n"
    ),
    "svc/pyproject.toml": (
        "[project]\nname = 'svc'\ndependencies = ['fastapi>=0.110', 'flask[async]==3.1.0; python_version>\"3.9\"']\n\n"
        "[project.optional-dependencies]\ndev = ['pytest']\n\n[dependency-groups]\nlint = ['ruff']\n\n"
        "[tool.poetry.dependencies]\npython = '^3.13'\nrequests = {version = '^2.32'}\n"
    ),
}

JS_REPO: dict[str, str] = {
    "web/package.json": (
        '{"name": "web", "main": "src/server.js", "dependencies": {"express": "^5.1.0"},'
        ' "devDependencies": {"jest": "^30.0.0"}}'
    ),
    "web/src/server.js": (
        "const express = require('express');\nconst users = require('./users');\n"
        "const { audit } = require('./audit');\n\nconst app = express();\n"
        "app.get('/users', users.listUsers);\napp.post('/users', (req, res) => res.json(audit('create')));\n"
        "app.route('/health').get(users.health);\n\napp.listen(3000);\n"
    ),
    "web/src/users.js": (
        "class Store {\n  all() { return []; }\n}\n\nclass UserStore extends Store {\n"
        "  active() { return this.all(); }\n}\n\n"
        "function listUsers(req, res) {\n  const store = new UserStore();\n  res.json(store.active());\n}\n\n"
        "const health = (req, res) => res.json({ ok: true });\n\nmodule.exports = { listUsers, health };\n"
    ),
    "web/src/audit.js": "function audit(action) {\n  return { action };\n}\n\nmodule.exports = { audit };\n",
    "web/src/users.test.js": (
        "const { listUsers } = require('./users');\n\n"
        "describe('users', () => {\n  it('lists users', () => {\n    listUsers({}, { json: () => null });\n  });\n});\n"
    ),
}

TS_REPO: dict[str, str] = {
    "ui/src/repository.ts": (
        "export interface Repository<T> {\n  find(id: string): T | undefined;\n}\n\n"
        "export abstract class BaseRepository<T> implements Repository<T> {\n"
        "  protected items: T[] = [];\n  find(id: string): T | undefined { return this.items[0]; }\n}\n"
    ),
    "ui/src/user.ts": (
        "import { Entity } from 'typeorm';\nimport { BaseRepository } from './repository';\n\n"
        "@Entity()\nexport class User {\n  id = '';\n}\n\n"
        "export class UserRepository extends BaseRepository<User> {\n"
        "  byName(name: string): User | undefined { return this.find(name); }\n}\n\n"
        "export default function makeRepository(): UserRepository {\n  return new UserRepository();\n}\n"
    ),
    "ui/src/App.tsx": (
        "import makeRepository from './user';\n\n"
        "export const App = ({ name }: { name: string }) => {\n"
        "  const repository = makeRepository();\n  return <div>{repository.byName(name)?.id}</div>;\n};\n"
    ),
}

JAVA_REPO: dict[str, str] = {
    "core/pom.xml": (
        "<project xmlns='http://maven.apache.org/POM/4.0.0'><version>2.0.0</version>"
        "<properties><spring.version>6.2.1</spring.version></properties><dependencies>"
        "<dependency><groupId>org.springframework</groupId><artifactId>spring-webmvc</artifactId>"
        "<version>${spring.version}</version></dependency>"
        "<dependency><groupId>org.junit.jupiter</groupId><artifactId>junit-jupiter</artifactId>"
        "<version>5.11.0</version><scope>test</scope></dependency></dependencies></project>"
    ),
    "core/build.gradle": (
        "dependencies {\n  implementation 'com.google.guava:guava:33.0.0-jre'\n"
        "  testImplementation group: 'org.mockito', name: 'mockito-core', version: '5.12.0'\n}\n"
    ),
    "core/src/main/java/com/bank/model/Account.java": (
        "package com.bank.model;\n\nimport jakarta.persistence.Entity;\nimport jakarta.persistence.ManyToOne;\n\n"
        "@Entity\npublic class Account {\n  @ManyToOne\n  private Customer owner;\n"
        "  public long limit() { return 10; }\n}\n"
    ),
    "core/src/main/java/com/bank/model/Customer.java": (
        "package com.bank.model;\n\n@jakarta.persistence.Entity\npublic class Customer {}\n"
    ),
    "core/src/main/java/com/bank/service/AccountService.java": (
        "package com.bank.service;\n\nimport com.bank.model.*;\n\n"
        "public class AccountService implements LimitService {\n"
        "  public long limitOf(Account account) { return account.limit() + bonus(); }\n"
        "  private long bonus() { return 0; }\n}\n"
    ),
    "core/src/main/java/com/bank/service/LimitService.java": (
        "package com.bank.service;\n\nimport com.bank.model.Account;\n\n"
        "public interface LimitService extends Comparable<LimitService> {\n  long limitOf(Account account);\n}\n"
    ),
    "core/src/main/java/com/bank/web/AccountController.java": (
        "package com.bank.web;\n\nimport com.bank.model.Account;\nimport com.bank.service.AccountService;\n"
        "import org.springframework.web.bind.annotation.*;\n\n"
        '@RestController\n@RequestMapping("/api/accounts")\npublic class AccountController {\n'
        "  private final AccountService service = new AccountService();\n\n"
        '  @GetMapping("/{id}/limit")\n  public long limit(@PathVariable Long id) {\n'
        "    Account account = new Account();\n    return service.limitOf(account);\n  }\n\n"
        '  @RequestMapping(value = "/{id}", method = RequestMethod.DELETE)\n  public void remove(Long id) {}\n\n'
        "  public static void main(String[] args) {}\n}\n"
    ),
    "core/src/test/java/com/bank/service/AccountServiceTest.java": (
        "package com.bank.service;\n\nimport org.junit.jupiter.api.Test;\n\n"
        "class AccountServiceTest {\n  @Test\n  void computesLimit() {\n"
        "    AccountService service = new AccountService();\n    service.limitOf(null);\n  }\n}\n"
    ),
}

ALL_LANGUAGES: dict[str, str] = {
    **PYTHON_REPO,
    **FLASK_FASTAPI_REPO,
    **JS_REPO,
    **TS_REPO,
    **JAVA_REPO,
}


def as_bytes(files: dict[str, str]) -> dict[str, bytes]:
    return {path: content.encode() for path, content in files.items()}


def make_zip(files: dict[str, str | bytes], *, root: str | None = "project-main") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            name = f"{root}/{path}" if root else path
            archive.writestr(name, content if isinstance(content, bytes) else content.encode())
    return buffer.getvalue()


def make_tar(files: dict[str, str | bytes], *, extra: list[tarfile.TarInfo] | None = None) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, content in files.items():
            data = content if isinstance(content, bytes) else content.encode()
            info = tarfile.TarInfo(path)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
        for info in extra or []:
            archive.addfile(info)
    return buffer.getvalue()
