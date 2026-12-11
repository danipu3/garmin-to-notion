import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv
from garminconnect import Garmin
from garminconnect.exceptions import GarminConnectAuthenticationError


@dataclass(frozen=True)
class GarminConfiguration:
    activity_fetch_limit: int


def get_garmin_client() -> tuple[Garmin, GarminConfiguration]:
    load_dotenv()

    print("Initializing Garmin client...")

    garmin_client = _get_garmin_client()
    garmin_configuration = _get_garmin_configuration()

    print("Garmin client authenticated successfully.")

    return garmin_client, garmin_configuration


def _get_garmin_client() -> Garmin:
    token_file = Path(
        os.getenv("GARMIN_TOKEN_FILE", "~/.garminconnect/garmin_tokens.json")
    ).expanduser()

    # The token is kept in a file (not passed inline) so the library writes the
    # refreshed token back to it. Garmin returns a new refresh token on every
    # refresh, so the old one stops working after a few days. The workflow
    # copies this file back to the GARMIN_AUTH_TOKEN secret after each run, and
    # the later scripts of the same run reuse the refreshed token from the file.
    if not token_file.exists():
        garmin_auth_token = os.getenv("GARMIN_AUTH_TOKEN")

        if not garmin_auth_token:
            raise ValueError(
                "GARMIN_AUTH_TOKEN is required. "
                "See README_AUTH_SETUP.md for instructions on generating a token."
            )

        token_file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        token_file.write_text(garmin_auth_token)
        token_file.chmod(0o600)

    garmin_client = Garmin()

    try:
        garmin_client.login(tokenstore=str(token_file))
    except GarminConnectAuthenticationError:
        print(
            "Garmin rejected the saved token (it has expired or been revoked). "
            "Generate a new one as explained in README_AUTH_SETUP.md and "
            "update the GARMIN_AUTH_TOKEN secret."
        )
        raise

    garmin_client.client.dump(str(token_file))

    return garmin_client


def _get_garmin_configuration():
    return GarminConfiguration(
        activity_fetch_limit=int(os.getenv("GARMIN_ACTIVITIES_FETCH_LIMIT", "10")),
    )
