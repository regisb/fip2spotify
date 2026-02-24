#! /usr/bin/env python
import argparse
import base64
import datetime
import enum
from glob import glob
import http.server
import json
import os
import pathlib
import secrets
import sys
import typing as t
import urllib.parse
import urllib.request
import webbrowser


class FipRadios(enum.Enum):
    FIP = "fip"
    CULTES = "fip_cultes"
    ELECTRO = "fip_electro"
    GROOVE = "fip_groove"
    HIPHOP = "fip_hiphop"
    JAZZ = "fip_jazz"
    METAL = "fip_metal"
    NOUVEAUTES = "fip_nouveautes"
    POP = "fip_pop"
    REGGAE = "fip_reggae"
    ROCK = "fip_rock"
    SACRE_FRANCAIS = "fip_sacre_francais"
    MONDE = "fip_world"


SPOTIFY_PLAYLISTS = {
    # https://open.spotify.com/playlist/6KCXLNTvSgioIwuHdKhzdD?si=824108af9db74ffb
    FipRadios.FIP.value: "2cdrNoiMJaOcn3qlZR1bY4",
    FipRadios.CULTES.value: "3wqdKRfLSAlTSpALi24Ugl",
    FipRadios.ELECTRO.value: "2MAeZlCNTUqiCjelkomI9u",
    FipRadios.METAL.value: "6KCXLNTvSgioIwuHdKhzdD",
    FipRadios.GROOVE.value: "30iiHdIEQSK4ux4PYw1AK5",
    FipRadios.HIPHOP.value: "3mWCWFC29a17r0PzR2Ve7h",
    FipRadios.JAZZ.value: "40hphA1VtfN7BfEYuOLULl",
    FipRadios.NOUVEAUTES.value: "1fPUbEob7fnGpRWZoi5QK7",
    FipRadios.POP.value: "1GrDnoa2FMI4IbWQQNXmiI",
    FipRadios.REGGAE.value: "0G4NzZ4v9jUj6dA4E4cl8P",
    FipRadios.ROCK.value: "6QB7FFlp4n5mHJOGoYEyZN",
    FipRadios.SACRE_FRANCAIS.value: "2IWB4zc88guis3N0XgRNCY",
    FipRadios.MONDE.value: "66j3zWfLJYZGVcpyKy1A6k",
}

LOG_FILE_FORMAT = "%Y%m%d-%H:%M:%S.json"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch songs and update Spotify playlists"
    )
    subparsers = parser.add_subparsers(help="Subparsers help")

    parser_fetch = subparsers.add_parser(
        "fetch", help="Fetch last titles and save them to disk"
    )
    parser_fetch.add_argument("radio", choices=[r.value for r in FipRadios])
    parser_fetch.set_defaults(func=fetch_fip_songs)

    parser_update = subparsers.add_parser(
        "update", help="Push FIP titles to Spotify playlists"
    )
    parser_update.add_argument(
        "radios", choices=[r.value for r in FipRadios] + ["all"], nargs="+"
    )
    parser_update.set_defaults(func=update_playlists)

    args = parser.parse_args()
    if hasattr(args, "func"):
        args.func(args)
    else:
        parser.print_help()


########################### PARSER FUNCTIONS


def fetch_fip_songs(args) -> None:
    """
    Print songs every day, never stop.
    """
    radio: str = args.radio
    start_time = datetime.datetime.now()

    # Check oldest fetched song from radio
    log_files = sorted(
        glob(str(pathlib.Path(__file__).parent / "logs" / radio / "*.json"))
    )
    if log_files:
        start_time = datetime.datetime.strptime(
            os.path.basename(log_files[0]), LOG_FILE_FORMAT
        )

    fetch_fip_songs_from(radio, start_time)


def update_playlists(args) -> None:
    """
    Update Spotify playlists based on last songs from FIP radios.
    """
    radios: list[str] = args.radios
    if "all" in radios:
        radios = [r.value for r in FipRadios]
    for radio in radios:
        update_playlist(radio)


########################### FIP FUNCTIONS


def fetch_fip_songs_from(radio: str, start_time: datetime.datetime) -> None:
    offset_days = 0
    while True:
        from_day = start_time - datetime.timedelta(days=offset_days)
        to_day = start_time - datetime.timedelta(days=offset_days - 1)
        for song in iter_fip_songs(radio, from_day, to_day):
            dt = datetime.datetime.fromtimestamp(song["start"])
            print(
                f"{dt} {song['firstLine']} - {song['secondLine']} - {song['thirdLine']}"
            )
        offset_days += 1


def iter_last_fip_songs_with_spotify_uri(radio: str) -> t.Iterable[tuple[str, t.Any]]:
    """
    Iterate over the songs from the last few hours
    """
    until_time = datetime.datetime.now()
    from_time = until_time - datetime.timedelta(hours=2)
    for song in iter_fip_songs(radio, from_time, until_time):
        # Find the spotify track url, if present
        # print(song)
        spotify_track_url = ""
        for link in song["links"]:
            if link["label"] == "spotify":
                spotify_track_url = link["url"]
                break
        if spotify_track_url:
            yield spotify_track_url, song


def iter_fip_songs(
    radio: str, from_time: datetime.datetime, to_time: datetime.datetime
) -> t.Iterator[t.Any]:
    """
    Example url:
    Example song data: see song-example.json
    """
    base_url = "https://www.radiofrance.fr/api/songs"
    from_timestamp = int(from_time.timestamp())
    to_timestamp = int(to_time.timestamp())
    cursor = ""
    while cursor is not None:
        parameters: dict[str, str] = {
            "station": radio,
            "start": str(from_timestamp),
            "stop": str(to_timestamp),
        }
        if cursor:
            parameters["pageCursor"] = cursor
        url = f"{base_url}?{urllib.parse.urlencode(parameters)}"
        # print(url)
        try:
            response = urllib.request.urlopen(url)
        except:
            print(f"Failed to fetch {url}", file=sys.stderr)
            raise
        response_data = json.loads(response.read())
        for song in response_data["songs"]:
            save_fip_song(radio, song)
            yield song
        cursor = response_data.get("next")


def save_fip_song(radio: str, song: t.Any):
    dt = datetime.datetime.fromtimestamp(song["start"])
    dest_dir = os.path.join(os.path.dirname(__file__), "logs", radio)
    dest_filename = dt.strftime(LOG_FILE_FORMAT)
    dest_path = os.path.join(dest_dir, dest_filename)
    os.makedirs(dest_dir, exist_ok=True)
    with open(dest_path, "w", encoding="utf8") as f:
        json.dump(song, f, indent=2)


########################### SPOTIFY FUNCTIONS


def create_spotify_playlists(title: str) -> str:
    """
    To be called just once
    """
    client = SpotifyClient()
    response = client.call(
        "/me/playlists",
        "POST",
        {
            "name": title,
            "description": f"Les derniers morceaux joués sur {title}, mis à jour toutes les heures",
            "public": True,
        },
    )
    return response["id"]


def update_playlist(radio: str) -> t.Any:
    """
    Fill playlist with the songs from the last 2 hours
    """
    print(f"============= {radio}")
    spotify_track_uris = []
    for spotify_track_url, song in iter_last_fip_songs_with_spotify_uri(radio):
        print(f"{song['firstLine']} - {song['secondLine']} - {song['thirdLine']}")
        spotify_track_uri = spotify_track_url.replace(
            "https://open.spotify.com/track/", "spotify:track:"
        )
        spotify_track_uris.append(spotify_track_uri)

    spotify_client = SpotifyClient()
    # https://developer.spotify.com/documentation/web-api/reference/reorder-or-replace-playlists-items
    return spotify_client.call(
        f"/playlists/{SPOTIFY_PLAYLISTS[radio]}/items",
        "PUT",
        {"uris": spotify_track_uris},
    )


class SpotifyClient:
    """
    Handle Spotify authentication, which is a pain in the ass.
    """

    # https://developer.spotify.com/dashboard/8496452e7ae74b47b862cdcbd006b935
    CREDS_FILE = pathlib.Path(__file__).parent / "creds" / "spotify_client.json"
    TOKEN_FILE = pathlib.Path(__file__).parent / "creds" / "spotify_token.json"

    def __init__(self) -> None:
        self._access_token = ""
        self._creds = json.loads(self.CREDS_FILE.read_text())

    @property
    def client_id(self) -> str:
        return self._creds["CLIENT_ID"]

    @property
    def client_secret(self) -> str:
        return self._creds["CLIENT_SECRET"]

    @property
    def redirect_uri(self) -> str:
        return self._creds["REDIRECT_URI"]

    @property
    def access_token(self) -> str:
        """
        Uses the Authorization Code flow so we get a user-scoped token
        that can modify playlists.
        https://developer.spotify.com/documentation/web-api/tutorials/code-flow
        """
        if not self._access_token:
            token_data = self._load_token()
            if token_data and "refresh_token" in token_data:
                try:
                    self._access_token = self._refresh_access_token(
                        token_data["refresh_token"]
                    )
                    return self._access_token
                except urllib.error.HTTPError:
                    pass
            self._authorize()
        return self._access_token

    def _basic_auth_header(self) -> str:
        credentials = base64.b64encode(
            f"{self.client_id}:{self.client_secret}".encode()
        ).decode()
        return f"Basic {credentials}"

    def _load_token(self) -> dict[str, t.Any] | None:
        try:
            return json.loads(self.TOKEN_FILE.read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def _save_token(self, data: dict[str, t.Any]) -> None:
        self.TOKEN_FILE.write_text(json.dumps(data, indent=2))

    def _authorize(self) -> None:
        """Open browser for user to grant access, then exchange the code."""
        state = secrets.token_urlsafe(16)
        params = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "response_type": "code",
                "redirect_uri": self.redirect_uri,
                "scope": "playlist-modify-public playlist-modify-private",
                "state": state,
            }
        )
        auth_url = f"https://accounts.spotify.com/authorize?{params}"

        code: str | None = None

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                nonlocal code
                qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                code = qs.get("code", [None])[0]  # type: ignore[assignment]
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"Authorization successful. You can close this tab.")

            # pylint: disable=redefined-builtin
            def log_message(self, format: str, *args: t.Any) -> None:
                pass

        server = http.server.HTTPServer(("localhost", 8888), _Handler)
        print(f"Opening browser for Spotify authorization...\n{auth_url}")
        webbrowser.open(auth_url)
        server.handle_request()
        server.server_close()

        if not code:
            raise RuntimeError("Authorization failed: no code received")

        self._exchange_code(code)

    def _exchange_code(self, code: str) -> None:
        data = urllib.parse.urlencode(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
            }
        ).encode()
        request = urllib.request.Request(
            "https://accounts.spotify.com/api/token",
            method="POST",
            data=data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Authorization": self._basic_auth_header(),
            },
        )
        with urllib.request.urlopen(request) as f:
            response_data = json.loads(f.read().decode())
        self._access_token = response_data["access_token"]
        self._save_token(response_data)

    def _refresh_access_token(self, refresh_token: str) -> str:
        data = urllib.parse.urlencode(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh_token,
            }
        ).encode()
        request = urllib.request.Request(
            "https://accounts.spotify.com/api/token",
            method="POST",
            data=data,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Authorization": self._basic_auth_header(),
            },
        )
        with urllib.request.urlopen(request) as f:
            response_data = json.loads(f.read().decode())
        # Persist (refresh_token may be rotated)
        saved = self._load_token() or {}
        saved.update(response_data)
        self._save_token(saved)
        return response_data["access_token"]

    def call(self, endpoint: str, method: str, data: t.Any) -> t.Any:
        request = urllib.request.Request(
            f"https://api.spotify.com/v1{endpoint}",
            method=method,
            data=json.dumps(data).encode(),
            headers={
                "Authorization": f"Bearer {self.access_token}",
                "Content-Type": "application/json",
            },
        )
        response = urllib.request.urlopen(request)
        return json.loads(response.read().decode())


if __name__ == "__main__":
    main()
