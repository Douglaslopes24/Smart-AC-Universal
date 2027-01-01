"""Os dois canais: quem é o robô ou o número, se está respondendo e quando se pode enviar."""

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable, Coroutine
from typing import Any

import httpx
from redis.asyncio import Redis

from backend.core.bus import EventBus, dumps
from backend.core.clock import utcnow
from backend.core.config import Settings
from backend.core.crypto import SecretUnreadableError, decrypt
from backend.database.models import Integration
from backend.database.session import Database
from backend.notifications import telegram, whatsapp
from backend.notifications.catalog import Channel
from backend.notifications.delivery import DeliveryError, Messenger
from backend.notifications.samples import SAMPLES
from backend.notifications.state import FRESH_SECONDS, status_key

logger = logging.getLogger(__name__)

_FIRST_WAIT, _LONGEST_WAIT = 5.0, 300.0
# Com o token recusado, insistir só serve para a conta ser bloqueada.
_REFUSED_WAIT = 1800.0
# De quanto em quanto tempo a conta é consultada de novo, mesmo com tudo bem.
_EXAMINE_SECONDS = 600.0
# A aprovação de um modelo costuma vir em minutos, e sem ela o alerta só chega a quem escreveu há pouco.
_APPROVAL_SECONDS = 55.0


class Line(ABC):
    channel: Channel

    def __init__(
        self, settings: Settings, db: Database, redis: Redis, bus: EventBus, http: httpx.AsyncClient
    ) -> None:
        self.settings = settings
        self.db = db
        self.redis = redis
        self.bus = bus
        self.http = http
        self.messenger: Messenger | None = None
        # Ligado no painel, mesmo que não esteja funcionando.
        self.enabled = False
        # Acabou de voltar a funcionar. Quem envia olha o que atrasou e desmarca.
        self.reopened = False
        # Acorda quem espera para enviar.
        self.wake = asyncio.Event()
        self.failures = 0
        self._ready_at = 0.0
        self._examined_at = -_EXAMINE_SECONDS
        self._fits: object = None
        self._status: dict[str, Any] = {"state": "off", "detail": None, "info": {}, "since": utcnow()}

    @property
    @abstractmethod
    def simulation(self) -> bool:
        """As mensagens vão para um servidor de testes."""

    @abstractmethod
    def build(self, config: dict[str, Any], secret: str) -> Messenger: ...

    @abstractmethod
    async def examine(self) -> dict[str, Any]:
        """Pergunta ao outro lado quem somos. Falha se não houver contato ou se o token não servir."""

    @property
    def usable(self) -> bool:
        return self.messenger is not None

    @property
    def online(self) -> bool:
        return self.messenger is not None and self._status["state"] == "online"

    @property
    def rhythm(self) -> float:
        """Segundos entre duas consultas, com tudo bem."""
        return _EXAMINE_SECONDS

    def can_send(self, _: str) -> bool:
        """``kind`` é ``video``, ``photo`` ou ``text``."""
        return True

    # ------------------------------------------------------------ cadastro

    async def follow(self, *, again: bool = False) -> None:
        """Mantém o canal de acordo com o que está salvo. ``again`` é um pedido de nova tentativa."""
        async with self.db.session() as session:
            saved = await session.get(Integration, self.channel)
        self.enabled = saved is not None and saved.enabled and bool(saved.secret_encrypted)
        if saved is None or not saved.secret_encrypted or not self.enabled:
            await self._replace(None, None)
            await self.tell("off")
            return
        fits = (saved.config, saved.secret_encrypted)
        if again or fits != self._fits:
            try:
                secret = decrypt(saved.secret_encrypted, self.channel)
            except SecretUnreadableError:
                await self._replace(None, None)
                await self.tell("error", "O token salvo não pôde ser lido. Cole o token de novo.")
                return
            await self._replace(self.build(saved.config, secret), fits)
            await self.tell("connecting")
            self.failures, self._ready_at, self._examined_at = 0, 0.0, -_EXAMINE_SECONDS
        await self.check()

    async def _replace(self, messenger: Messenger | None, fits: object) -> None:
        self.messenger, self._fits = messenger, fits
        self.wake.set()

    async def check(self) -> None:
        """Confere o outro lado, se já é hora."""
        now = time.monotonic()
        due = self._examined_at + self.rhythm if self.online else self._ready_at
        if self.messenger is None or now < due:
            await self.write()
            return
        messenger = self.messenger
        try:
            info = await self.examine()
        except DeliveryError as exc:
            if messenger is self.messenger:
                await self.trouble(exc)
            return
        if messenger is not self.messenger:
            return  # as credenciais mudaram enquanto ele respondia
        self._examined_at, self.failures, self._ready_at = time.monotonic(), 0, 0.0
        self.reopened = self.reopened or not self.online
        await self.tell("online", self.remark(info), info)
        self.wake.set()

    def remark(self, _: dict[str, Any]) -> str | None:
        """Algo que a pessoa precisa saber, mesmo com o canal funcionando."""
        return None

    # ------------------------------------------------------------ envio

    def waits(self) -> float:
        """Segundos até poder enviar. Zero é agora."""
        return max(0.0, self._ready_at - time.monotonic())

    async def trouble(self, error: DeliveryError) -> None:
        """O canal inteiro parou: espera antes de tentar de novo, cada vez mais."""
        self.failures += 1
        refused = not error.retry
        wait = (
            _REFUSED_WAIT if refused else error.after or min(_FIRST_WAIT * 2 ** (self.failures - 1), _LONGEST_WAIT)
        )
        self._ready_at = time.monotonic() + wait
        # Um pedido de espera do outro lado é normal em um dia movimentado. Só preocupa se não parar.
        if refused or error.after is None or self.failures > 5:
            if self.online or self.failures == 1:
                logger.warning("Alertas pelo %s parados: %s", self.channel.capitalize(), error)
            await self.tell("error", str(error))

    async def worked(self) -> None:
        self.failures = 0
        if not self.online and self.messenger is not None:
            await self.tell("online")

    # ------------------------------------------------------------ situação

    async def tell(self, state: str, detail: str | None = None, info: dict[str, Any] | None = None) -> None:
        now = {"state": state, "detail": detail, "info": self._status["info"] if info is None else info}
        if state == "off":
            now["info"] = {}
        if any(self._status[key] != value for key, value in now.items()):
            since = self._status["since"] if state == self._status["state"] else utcnow()
            self._status = {**now, "since": since}
            await self.write()
            await self.bus.publish("integration.status", {"key": self.channel, **self._shown()})
            return
        await self.write()

    def _shown(self) -> dict[str, Any]:
        return {**self._status, "simulation": self.simulation}

    async def write(self) -> None:
        await self.redis.set(status_key(self.channel), dumps(self._shown()), ex=FRESH_SECONDS)


Listener = Callable[[telegram.TelegramBot], Coroutine[Any, Any, None]]


class TelegramLine(Line):
    channel: Channel = "telegram"

    def __init__(self, *args: Any, listener: Listener | None = None) -> None:
        super().__init__(*args)
        self.listener = listener
        self._listening: asyncio.Task[None] | None = None
        # Por que os botões não respondem, mesmo com o envio funcionando.
        self._deaf: str | None = None

    @property
    def simulation(self) -> bool:
        return self.settings.telegram_url != telegram.OFFICIAL

    def build(self, _: dict[str, Any], secret: str) -> Messenger:
        self._deaf = None
        return telegram.TelegramBot(secret, self.settings.telegram_url, self.http)

    @property
    def bot(self) -> telegram.TelegramBot | None:
        return self.messenger if isinstance(self.messenger, telegram.TelegramBot) else None

    async def examine(self) -> dict[str, Any]:
        assert self.bot is not None
        about = await self.bot.me()
        return {"name": about.get("first_name"), "username": about.get("username")}

    def remark(self, _: dict[str, Any]) -> str | None:
        return self._deaf

    async def check(self) -> None:
        await super().check()
        if self.online and self.listener and (self._listening is None or self._listening.done()):
            self._listening = asyncio.create_task(self._listen(), name="robô do Telegram")

    async def _replace(self, messenger: Messenger | None, fits: object) -> None:
        await self.stop()
        await super()._replace(messenger, fits)

    async def stop(self) -> None:
        job, self._listening = self._listening, None
        if job is not None:
            job.cancel()
            await asyncio.gather(job, return_exceptions=True)

    async def _listen(self) -> None:
        """Recebe o que as pessoas escrevem e tocam. Se outro programa usa o mesmo robô, diz e tenta mais tarde."""
        assert self.listener is not None
        while (bot := self.bot) is not None:
            try:
                await self.listener(bot)
            except telegram.ListenError as exc:
                await self._hear(str(exc))
                await asyncio.sleep(60)
            except DeliveryError as exc:
                # O envio tem a sua própria espera: aqui basta não insistir.
                logger.info("O robô do Telegram parou de ouvir: %s", exc)
                await asyncio.sleep(exc.after or 10)
                if not exc.retry:
                    await self.trouble(exc)
                    return
            except Exception:
                logger.exception("Falha ao tratar uma resposta do Telegram")
                await asyncio.sleep(5)

    async def _hear(self, problem: str | None) -> None:
        if problem != self._deaf:
            self._deaf = problem
            if self.online:
                await self.tell("online", problem)

    async def heard(self) -> None:
        """Uma pergunta por novidades foi respondida."""
        await self._hear(None)


class WhatsAppLine(Line):
    channel: Channel = "whatsapp"
    # Os modelos que existem na conta, e o que houve com os que faltam.
    _creating = False

    @property
    def simulation(self) -> bool:
        return self.settings.whatsapp_url != whatsapp.OFFICIAL

    def build(self, config: dict[str, Any], secret: str) -> Messenger:
        account = whatsapp.Account(config["phone_id"], config["account_id"], secret)
        return whatsapp.WhatsAppBusiness(account, self.settings.whatsapp_url, self.http)

    @property
    def business(self) -> whatsapp.WhatsAppBusiness | None:
        return self.messenger if isinstance(self.messenger, whatsapp.WhatsAppBusiness) else None

    @property
    def rhythm(self) -> float:
        templates = self._status["info"].get("templates", {})
        waiting = any(template["status"] in ("PENDING", "IN_APPEAL") for template in templates.values())
        return _APPROVAL_SECONDS if waiting else _EXAMINE_SECONDS

    def can_send(self, kind: str) -> bool:
        approved = self.business.approved if self.business else ()
        return not approved or whatsapp.TEMPLATES[kind].name in approved  # type: ignore[index]

    async def examine(self) -> dict[str, Any]:
        business = self.business
        assert business is not None
        number = await business.number()
        found = await business.templates()
        app_id, ends = await business.about_token()
        return {
            **number, "app_id": app_id, "expires_at": ends, "creating": False,
            "templates": {
                kind: {"name": template.name, **found.get(template.name, {"status": None, "reason": None})}
                for kind, template in whatsapp.TEMPLATES.items()
            },
        }  # fmt: skip

    def remark(self, info: dict[str, Any]) -> str | None:
        if info["expires_at"] and (info["expires_at"] - utcnow()).total_seconds() < 7 * 86_400:
            return "O token deste número vence em poucos dias. Crie um permanente, de usuário do sistema."
        return None

    async def create_templates(self) -> None:
        """Pede à Meta a aprovação dos modelos que faltam na conta."""
        business = self.business
        if business is None or not self.online or self._creating:
            return
        self._creating = True
        refused: dict[str, str] = {}
        try:
            info = self._status["info"]
            await self.tell("online", self._status["detail"], {**info, "creating": True})
            for kind, template in info["templates"].items():
                if template["status"] is None:
                    try:
                        await business.create(kind, info["app_id"], SAMPLES.get(kind))
                    except DeliveryError as exc:
                        refused[kind] = str(exc)
        finally:
            self._creating = False
        try:
            info = await self.examine()
        except DeliveryError as exc:
            await self.trouble(exc)
            return
        for kind, text in refused.items():
            if info["templates"][kind]["status"] is None:
                info["templates"][kind]["reason"] = text
        await self.tell("online", self.remark(info), info)

    async def refresh(self) -> None:
        """A lista de modelos mudou do lado da Meta."""
        self._examined_at = -_EXAMINE_SECONDS
        await self.check()
