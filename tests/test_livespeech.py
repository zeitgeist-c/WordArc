"""Tests for the Gemini Live streaming engine (livespeech)."""


def test_setup_message_smart():
    from livespeech import LiveSession
    session = LiveSession(api_key="k", mode="SMART")
    message = session._setup_message()
    assert message["setup"]["model"] == "models/gemini-transcribe-live-1"
    assert message["setup"]["inputAudioTranscription"] == {"mode": "SMART"}


def test_setup_message_verbatim():
    from livespeech import LiveSession
    session = LiveSession(api_key="k", mode="verbatim")
    message = session._setup_message()
    assert message["setup"]["inputAudioTranscription"] == {"mode": "VERBATIM"}


def test_setup_message_unknown_mode_falls_back_to_smart():
    from livespeech import LiveSession
    session = LiveSession(api_key="k", mode="mumble")
    message = session._setup_message()
    assert message["setup"]["inputAudioTranscription"] == {"mode": "SMART"}


def test_setup_message_selects_live_model_with_default_fallback():
    from livespeech import LiveSession, normalize_model
    assert normalize_model("") == "models/gemini-transcribe-live-1"
    assert normalize_model("unknown-model") == "models/gemini-transcribe-live-1"
    assert normalize_model("gemini-3.5-transcribe-live") == "models/gemini-3.5-transcribe-live"
    session = LiveSession(api_key="k", mode="SMART", model="gemini-3.5-transcribe-live")
    assert session._setup_message()["setup"]["model"] == "models/gemini-3.5-transcribe-live"


def test_setup_message_uses_manual_vad_for_smart_and_auto_for_verbatim():
    from livespeech import LiveSession
    smart = LiveSession(api_key="k", mode="SMART")._setup_message()["setup"]
    verbatim = LiveSession(api_key="k", mode="VERBATIM")._setup_message()["setup"]
    assert smart["realtimeInputConfig"] == {
        "automaticActivityDetection": {"disabled": True},
    }
    assert "realtimeInputConfig" not in verbatim


def test_setup_message_language_and_custom_vocabulary():
    from livespeech import LiveSession, language_codes, parse_custom_vocabulary
    assert language_codes("auto") == []
    assert language_codes("") == []
    assert language_codes("tr") == ["tr-TR"]
    assert language_codes("en") == ["en-US"]
    assert language_codes("de") == ["de-DE"]
    assert language_codes("ar") == ["ar-EG"]
    assert language_codes("pt-BR") == ["pt-BR"]
    terms = parse_custom_vocabulary(
        "WordArc, Supabase; wordarc\nFastAPI\n"
        "This is a very long instruction sentence that should not be passed as vocabulary term.")
    assert terms == ["WordArc", "Supabase", "FastAPI"]
    msg = LiveSession(api_key="k", mode="SMART", language="tr",
                      prompt="WordArc, Supabase")._setup_message()["setup"]
    assert msg["inputAudioTranscription"]["languageCodes"] == ["tr-TR"]
    assert msg["inputAudioTranscription"]["customVocabulary"] == ["WordArc", "Supabase"]


def test_smart_final_replaces_even_when_rewritten():
    from livespeech import LiveSession
    session = LiveSession(api_key="k", mode="SMART")
    _feed(session,
          {"serverContent": {"inputTranscription": {"text": "arka tarafta sey yapalim"}}},
          {"serverContent": {"inputTranscription": {"text": "arka tarafta geri bildirim kuralim"}}})
    assert session.preview() == "arka tarafta geri bildirim kuralim"


def test_verbatim_final_appends_distinct_segments():
    from livespeech import LiveSession
    session = LiveSession(api_key="k", mode="VERBATIM")
    _feed(session,
          {"serverContent": {"inputTranscription": {"text": "ilk cumle"}}},
          {"serverContent": {"inputTranscription": {"text": "ikinci cumle"}}})
    assert session.preview() == "ilk cumle ikinci cumle"


def test_smart_empty_final_clears_buffer():
    from livespeech import LiveSession
    session = LiveSession(api_key="k", mode="SMART")
    _feed(session,
          {"serverContent": {"inputTranscription": {"text": "silinecek"}}},
          {"serverContent": {"interimInputTranscription": {"text": "hepsini sil"}}},
          {"serverContent": {"inputTranscription": {}}})
    assert session.preview() == ""


def test_frame_roundtrip_over_socketpair():
    import socket
    from livespeech import _Socket, _send_frame, _read_message
    left, right = socket.socketpair()
    try:
        sender = _Socket(left, bytearray())
        reader = _Socket(right, bytearray())
        carry = bytearray()
        _send_frame(sender, 1, b'{"hello": "dunya"}')
        assert _read_message(reader, carry, 5) == b'{"hello": "dunya"}'
    finally:
        left.close()
        right.close()


def test_frame_answers_ping_with_pong():
    import socket
    from livespeech import _Socket, _send_frame, _read_message
    left, right = socket.socketpair()
    try:
        sender = _Socket(left, bytearray())
        reader = _Socket(right, bytearray())
        carry = bytearray()
        _send_frame(sender, 9, b"ping-data")
        # A ping is not a user message on its own; the next real
        # message is read and the pong has been written back.
        _send_frame(sender, 1, b"after")
        assert _read_message(reader, carry, 5) == b"after"
        import select
        assert select.select([left], [], [], 1)[0], "pong was not written"
    finally:
        left.close()
        right.close()


def test_redact_masks_api_key():
    from livespeech import _redact
    out = _redact("hata: key SECRETKEY reddedildi", "SECRETKEY")
    assert "SECRETKEY" not in out
    assert "reddedildi" in out


def test_connect_handshake_carries_key_and_upgrades():
    from livespeech import _Socket, _connect

    sent = []

    class FakeSock:
        def sendall(self, data):
            sent.append(bytes(data))

        def recv(self, size):
            return (b"HTTP/1.1 101 Switching Protocols\r\n"
                    b"Upgrade: websocket\r\n"
                    b"Connection: Upgrade\r\n\r\n")

        def settimeout(self, value):
            pass

        def close(self):
            pass

    holder = _connect("DUMMYKEY", socket_factory=lambda host, port, timeout: FakeSock())
    assert isinstance(holder, _Socket)
    request = b"".join(sent).decode("ascii")
    assert "key=DUMMYKEY" in request
    assert "Upgrade: websocket" in request


def test_connect_rejects_non_101_status():
    from livespeech import LiveError, _connect

    class FakeSock:
        def sendall(self, data):
            pass

        def recv(self, size):
            return b"HTTP/1.1 401 Unauthorized\r\n\r\n"

        def settimeout(self, value):
            pass

        def close(self):
            pass

    try:
        _connect("DUMMYKEY", socket_factory=lambda host, port, timeout: FakeSock())
    except LiveError:
        return
    raise AssertionError("a 401 handshake was accepted")


def _feed(session, *messages):
    for message in messages:
        session._apply(message)


def test_interim_then_final_has_no_duplication():
    from livespeech import LiveSession
    session = LiveSession(api_key="k")
    _feed(session,
          {"serverContent": {"interimInputTranscription": {"text": "merha"}}})
    assert session.preview() == "merha"
    _feed(session,
          {"serverContent": {"inputTranscription": {"text": "merhaba"}}})
    assert session.preview() == "merhaba"


def test_extending_final_replaces_previous():
    from livespeech import LiveSession
    session = LiveSession(api_key="k")
    _feed(session,
          {"serverContent": {"inputTranscription": {"text": "merhaba"}}},
          {"serverContent": {"inputTranscription": {"text": "merhaba dünya"}}})
    assert session.preview() == "merhaba dünya"


def test_server_error_sets_redacted_error():
    from livespeech import LiveSession
    session = LiveSession(api_key="SECRETKEY")
    _feed(session, {"error": {"message": "key SECRETKEY invalid"}})
    assert session.error
    assert "SECRETKEY" not in session.error


def _server_send(sock, payload):
    """Write an unmasked frame like the server does (test helper)."""
    import json
    raw = json.dumps(payload).encode("utf-8")
    header = bytearray([0x80 | 1])
    assert len(raw) < 126
    header.append(len(raw))
    sock.sendall(bytes(header) + raw)


def _open_with_scripted_server(api_key="k", script=()):
    import socket
    from livespeech import LiveSession
    client_end, server_end = socket.socketpair()
    server_end.sendall(b"HTTP/1.1 101 Switching Protocols\r\n"
                       b"Upgrade: websocket\r\n"
                       b"Connection: Upgrade\r\n\r\n")
    for message in script:
        _server_send(server_end, message)
    session = LiveSession(api_key=api_key)
    session.open(socket_factory=lambda host, port, timeout: client_end)
    return session, server_end


def test_finish_returns_final_text():
    from livespeech import CHUNK
    session, server = _open_with_scripted_server(script=(
        {"setupComplete": {}},
        {"serverContent": {"inputTranscription": {"text": "merhaba dünya"}}},
        {"serverContent": {"generationComplete": True}},
    ))
    try:
        session.push(b"\x00" * CHUNK * 3)
        assert session.finish() == "merhaba dünya"
    finally:
        server.close()


def test_finish_without_speech_raises():
    from livespeech import CHUNK, LiveError
    session, server = _open_with_scripted_server(script=(
        {"setupComplete": {}},
        {"serverContent": {"generationComplete": True}},
    ))
    try:
        session.push(b"\x00" * CHUNK * 3)
        try:
            session.finish()
        except LiveError:
            return
        raise AssertionError("a silent recording returned text")
    finally:
        server.close()


def test_cancel_ends_thread():
    session, server = _open_with_scripted_server(script=(
        {"setupComplete": {}},
    ))
    try:
        session.cancel()
        assert session.done.wait(2)
    finally:
        server.close()


def test_open_without_key_raises():
    from livespeech import LiveError, LiveSession
    try:
        LiveSession(api_key="").open()
    except LiveError:
        return
    raise AssertionError("a session opened without a key")


def test_smart_final_drops_stale_interim_tail_after_completion():
    from livespeech import CHUNK
    session, server = _open_with_scripted_server(script=(
        {"setupComplete": {}},
        {"serverContent": {"interimInputTranscription": {
            "text": "bu bir iki uc dort bes"}}},
        {"serverContent": {"inputTranscription": {
            "text": "bu bir uc dort"}}},
        {"serverContent": {"generationComplete": True}},
    ))
    try:
        session.push(b"\x00" * CHUNK * 3)
        assert session.finish() == "bu bir uc dort"
    finally:
        server.close()


def test_finish_respects_pacing_for_replay():
    import time
    from livespeech import CHUNK
    session, server = _open_with_scripted_server(script=(
        {"setupComplete": {}},
        {"serverContent": {"inputTranscription": {"text": "hiz kontrollu"}}},
        {"serverContent": {"generationComplete": True}},
    ))
    try:
        session._pace_seconds = 0.04
        t0 = time.monotonic()
        session.push(b"\x00" * CHUNK * 4)
        assert session.finish() == "hiz kontrollu"
        assert time.monotonic() - t0 >= 0.09
    finally:
        server.close()


def test_smart_manual_vad_does_not_wait_forever_on_pure_silence():
    import time
    from livespeech import CHUNK, SilenceError
    session, server = _open_with_scripted_server(script=(
        {"setupComplete": {}},
    ))
    try:
        t0 = time.monotonic()
        session.push(b"\x00" * CHUNK * 3)
        try:
            session.finish()
        except SilenceError:
            assert time.monotonic() - t0 < 3.5
            return
        raise AssertionError("silent manual session returned text")
    finally:
        server.close()


def test_smart_mode_sends_activity_start_and_end_and_waits_past_early_gen_complete():
    import json
    import socket
    import threading
    from livespeech import CHUNK, LiveError, LiveSession, _Socket, _read_message

    client_end, server_end = socket.socketpair()
    received = []

    def serve():
        carry = bytearray()
        holder = _Socket(server_end, bytearray())
        try:
            server_end.recv(4096)
            server_end.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
            setup = json.loads(_read_message(holder, carry, 5).decode("utf-8"))
            received.append(setup)
            _server_send(server_end, {"setupComplete": {}})
            seen_activity_end = False
            sent_early = False
            while True:
                raw = _read_message(holder, carry, 5)
                if raw is None:
                    break
                msg = json.loads(raw.decode("utf-8"))
                received.append(msg)
                ri = msg.get("realtimeInput") or {}
                if "audio" in ri and not sent_early:
                    sent_early = True
                    _server_send(server_end, {
                        "serverContent": {
                            "inputTranscription": {"text": "ilk parca"},
                            "generationComplete": True,
                        },
                    })
                    _server_send(server_end, {
                        "serverContent": {
                            "interimInputTranscription": {"text": "ilk parca devam ediyor"},
                        },
                    })
                if "activityEnd" in ri:
                    seen_activity_end = True
                    _server_send(server_end, {
                        "serverContent": {
                            "inputTranscription": {"text": "ilk parca devam ediyor son"},
                            "generationComplete": True,
                        },
                    })
                    # Keep the socket open until the client closes so recv()
                    # does not see EOF while draining the tail window.
                    try:
                        _read_message(holder, carry, 2)
                    except LiveError:
                        pass
                    break
            assert seen_activity_end
        finally:
            server_end.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    session = LiveSession(api_key="k", mode="SMART", language="tr")
    session.open(socket_factory=lambda host, port, timeout: client_end)
    session.setup_ok.wait(5)
    session.push(b"\x00" * CHUNK * 3)
    out = session.finish()
    t.join(timeout=5)
    assert out == "ilk parca devam ediyor son"
    ri_keys = [next(iter(m["realtimeInput"])) for m in received if "realtimeInput" in m]
    assert ri_keys[0] == "activityStart"
    assert ri_keys[-1] == "activityEnd"


def test_auto_vad_waits_for_final_after_audio_stream_end_even_after_early_gen_complete():
    import json
    import socket
    import threading
    from livespeech import CHUNK, LiveError, LiveSession, _Socket, _read_message

    client_end, server_end = socket.socketpair()
    received = []

    def serve():
        carry = bytearray()
        holder = _Socket(server_end, bytearray())
        try:
            server_end.recv(4096)
            server_end.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
            _read_message(holder, carry, 5)
            _server_send(server_end, {"setupComplete": {}})
            sent_early = False
            while True:
                raw = _read_message(holder, carry, 5)
                if raw is None:
                    break
                msg = json.loads(raw.decode("utf-8"))
                received.append(msg)
                ri = msg.get("realtimeInput") or {}
                if "audio" in ri and not sent_early:
                    sent_early = True
                    _server_send(server_end, {
                        "serverContent": {
                            "inputTranscription": {"text": "birinci"},
                            "generationComplete": True,
                        },
                    })
                if "audioStreamEnd" in ri:
                    _server_send(server_end, {
                        "serverContent": {
                            "inputTranscription": {"text": "ikinci"},
                            "generationComplete": True,
                        },
                    })
                    try:
                        _read_message(holder, carry, 2)
                    except LiveError:
                        pass
                    break
        finally:
            server_end.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    session = LiveSession(api_key="k", mode="VERBATIM")
    session.open(socket_factory=lambda host, port, timeout: client_end)
    session.setup_ok.wait(5)
    session.push(b"\x00" * CHUNK * 3)
    out = session.finish()
    t.join(timeout=5)
    assert out == "birinci ikinci"


def test_open_with_keys_falls_over_to_second_key():
    import socket
    from livespeech import CHUNK, LiveSession
    ends = []
    for script in (
        ({"error": {"message": "API key not valid. Pass a valid key."}},),
        ({"setupComplete": {}},
         {"serverContent": {"inputTranscription": {"text": "ikinci anahtar"}}},
         {"serverContent": {"generationComplete": True}}),
    ):
        client_end, server_end = socket.socketpair()
        server_end.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
        for message in script:
            _server_send(server_end, message)
        ends.append((client_end, server_end))
    try:
        attempt = {"n": 0}

        def factory(host, port, timeout):
            client_end, _server = ends[attempt["n"]]
            attempt["n"] += 1
            return client_end

        session = LiveSession.open_with_keys(["BIRINCI", "IKINCI"], "SMART",
                                             socket_factory=factory)
        assert attempt["n"] == 2
        session.push(b"\x00" * CHUNK * 3)
        assert session.finish() == "ikinci anahtar"
    finally:
        for _client, server in ends:
            server.close()


def test_open_with_keys_all_rejected_raises():
    import socket
    from livespeech import LiveError, LiveSession
    client_end, server_end = socket.socketpair()
    try:
        server_end.sendall(b"HTTP/1.1 101 Switching Protocols\r\n\r\n")
        _server_send(server_end, {"error": {"message": "bad key"}})
        factory = lambda host, port, timeout: client_end
        try:
            LiveSession.open_with_keys(["KOTU"], "SMART",
                                       socket_factory=factory)
        except LiveError:
            return
        raise AssertionError("a rejected key was accepted")
    finally:
        server_end.close()
