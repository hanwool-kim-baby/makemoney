import pytest

from bot import config as cf
from bot.kis import KisClient


def test_default_is_paper(monkeypatch, tmp_path):
    for k in ("KIS_ENV", "KIS_REAL_CONFIRM"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("KIS_APP_KEY", "k"); monkeypatch.setenv("KIS_APP_SECRET", "s")
    monkeypatch.setenv("KIS_ACCOUNT_NO", "12345678-01"); monkeypatch.setenv("BOT_DATA_DIR", str(tmp_path))
    c = cf.load_config(env_file=None)
    assert c.is_paper and c.base_url == cf.PAPER_URL and c.cano == "12345678" and c.acnt_prdt_cd == "01"


@pytest.mark.parametrize("confirm", ["", "yes", "i_accept_real_money_risk"])
def test_real_blocked_without_exact_confirm(confirm):
    with pytest.raises(cf.ConfigError):
        cf.resolve_env("real", confirm)


def test_real_needs_both():
    assert cf.resolve_env("real", cf.REAL_CONFIRM_PHRASE) == ("real", cf.REAL_URL)


def test_client_refuses_real_url_in_paper(tmp_path):
    c = cf.Config(env="paper", base_url=cf.REAL_URL, app_key="k", app_secret="s", cano="1", acnt_prdt_cd="01",
                  capital=1e6, data_dir=tmp_path, telegram_token="", telegram_chat_id="", dry_run=True)
    with pytest.raises(cf.ConfigError):
        KisClient(c)


def test_paper_uses_paper_tr_ids(tmp_path):
    c = cf.Config(env="paper", base_url=cf.PAPER_URL, app_key="k", app_secret="s", cano="1", acnt_prdt_cd="01",
                  capital=1e6, data_dir=tmp_path, telegram_token="", telegram_chat_id="", dry_run=True)
    k = KisClient(c)
    assert k._tr("VTTC0012U", "TTTC0012U") == "VTTC0012U"


def test_bad_account_format(monkeypatch):
    monkeypatch.setenv("KIS_APP_KEY", "k"); monkeypatch.setenv("KIS_APP_SECRET", "s")
    monkeypatch.setenv("KIS_ACCOUNT_NO", "1234"); monkeypatch.delenv("KIS_ENV", raising=False)
    with pytest.raises(cf.ConfigError):
        cf.load_config(env_file=None)
