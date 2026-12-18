from browser_pilot.linked_downloads.command import _print_links, _redact_links


def test_linked_downloads_redacts_urls_in_returned_links_and_console(capsys) -> None:
    links = [
        {
            "target": "https://user:pass@portal.test/file.pdf?access_token=secret#state=nonce",
            "text": "Open https://portal.test/?api_key=label-secret",
            "download": "",
            "type": "",
            "title": "",
            "index": 0,
        }
    ]

    safe_links = _redact_links(links)
    _print_links(links)

    output = capsys.readouterr().out
    for value in (output, str(safe_links)):
        assert "user" not in value
        assert "pass" not in value
        assert "secret" not in value
        assert "nonce" not in value
    assert safe_links[0]["target"] == (
        "https://REDACTED@portal.test/file.pdf?access_token=REDACTED#state=REDACTED"
    )
