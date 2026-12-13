import uuid
from types import SimpleNamespace

import pytest

from app.api.deps import get_current_user
from app.core.exceptions import CredentialsException
from app.core.security import create_access_token


class FakeDB:
    def __init__(self, user):
        self.user = user

    async def scalar(self, statement):
        return self.user


def request_with(token: str | None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return SimpleNamespace(headers=headers)


def user(active: bool = True):
    return SimpleNamespace(id=uuid.uuid4(), is_active=active)


async def test_an_active_user_with_a_valid_token_is_returned() -> None:
    account = user()

    found = await get_current_user(request_with(create_access_token(str(account.id))), FakeDB(account))

    assert found is account


async def test_a_disabled_account_is_refused_with_401() -> None:
    account = user(active=False)

    with pytest.raises(CredentialsException) as raised:
        await get_current_user(request_with(create_access_token(str(account.id))), FakeDB(account))

    assert raised.value.status_code == 401
    assert raised.value.detail == "This account is disabled."


async def test_a_deleted_account_is_refused_with_401_not_404() -> None:
    token = create_access_token(str(uuid.uuid4()))

    with pytest.raises(CredentialsException) as raised:
        await get_current_user(request_with(token), FakeDB(None))

    assert raised.value.status_code == 401
    assert raised.value.detail == "This account no longer exists."


@pytest.mark.parametrize("token", [None, "not-a-jwt"])
async def test_a_missing_or_malformed_token_is_refused(token) -> None:
    with pytest.raises(CredentialsException):
        await get_current_user(request_with(token), FakeDB(user()))
