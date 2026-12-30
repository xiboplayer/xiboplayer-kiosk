"""The check against real TLS servers on this computer."""

import socket
import ssl
import subprocess
import threading

import pytest

from xiboplayer_kiosk.services import certificate
from xiboplayer_kiosk.services.certificate import Check, Outcome


def make_certificate(folder, name, *options):
    key, cert = folder / f"{name}.key", folder / f"{name}.crt"
    subprocess.run(
        ["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-keyout", str(key), "-out", str(cert), "-subj", f"/CN={name}", *options],
        check=True, capture_output=True,
    )
    return cert, key


@pytest.fixture
def serve():
    """Start a TLS server with a certificate; returns its port."""
    sockets = []

    def start(cert, key):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        listener = socket.create_server(("127.0.0.1", 0))
        sockets.append(listener)

        def answer():
            while True:
                try:
                    client, _ = listener.accept()
                except OSError:
                    return
                try:
                    context.wrap_socket(client, server_side=True).close()
                except OSError:
                    client.close()

        threading.Thread(target=answer, daemon=True).start()
        return listener.getsockname()[1]

    yield start
    for listener in sockets:
        listener.close()


def trusting(cert):
    return ssl.create_default_context(cafile=str(cert))


def test_trusted_when_the_system_knows_the_certificate(tmp_path, serve):
    cert, key = make_certificate(tmp_path, "localhost", "-addext", "subjectAltName=DNS:localhost")
    port = serve(cert, key)
    result = certificate.check(f"https://localhost:{port}/", context=trusting(cert))
    assert result == Check(Outcome.TRUSTED, "localhost")
    assert certificate.message(result) == ""


def test_refused_when_self_signed(tmp_path, serve):
    cert, key = make_certificate(tmp_path, "localhost", "-addext", "subjectAltName=DNS:localhost")
    result = certificate.check(f"https://localhost:{serve(cert, key)}/")
    assert result.outcome is Outcome.REFUSED
    assert "self-signed" in result.reason
    text = certificate.message(result)
    assert "localhost" in text
    assert certificate.INSTALL_COMMAND in text


def test_refused_when_made_for_another_address(tmp_path, serve):
    cert, key = make_certificate(tmp_path, "other", "-addext", "subjectAltName=DNS:other.test")
    result = certificate.check(f"https://localhost:{serve(cert, key)}/", context=trusting(cert))
    assert result.outcome is Outcome.REFUSED
    assert "another address" in result.reason


def test_refused_when_expired(tmp_path, serve):
    try:
        cert, key = make_certificate(
            tmp_path, "localhost", "-addext", "subjectAltName=DNS:localhost",
            "-not_before", "20200101000000Z", "-not_after", "20200102000000Z",
        )
    except subprocess.CalledProcessError:
        pytest.skip("this openssl cannot make an expired certificate")
    result = certificate.check(f"https://localhost:{serve(cert, key)}/", context=trusting(cert))
    assert result.outcome is Outcome.REFUSED
    assert "expired" in result.reason


@pytest.mark.parametrize(
    "url",
    ["", "http://localhost/", "https://", "https://[bad/", "https://localhost:99999/", "localhost", "https://a..b/"],
)
def test_nothing_to_say_about_other_addresses(url):
    result = certificate.check(url, timeout=1)
    assert result.outcome is Outcome.UNKNOWN
    assert certificate.message(result) == ""


def test_nothing_to_say_when_nobody_answers():
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
    assert certificate.check(f"https://127.0.0.1:{port}/", timeout=1).outcome is Outcome.UNKNOWN


def test_a_silent_server_does_not_hold_the_check():
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        assert certificate.check(f"https://127.0.0.1:{port}/", timeout=0.3).outcome is Outcome.UNKNOWN


def test_a_refusal_needs_a_host_and_a_reason():
    with pytest.raises(ValueError):
        Check(Outcome.REFUSED, "cms.test")
    with pytest.raises(ValueError):
        Check(Outcome.REFUSED, "", "it has expired")
