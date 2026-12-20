"""Asks Claude what a map picture shows, for the library's catalogue: title, region, period, keywords.

Needs the `anthropic` package and Claude API credentials (ANTHROPIC_API_KEY, or `ant auth login`).
Each picture is one request and is billed to that account. The rest of Map Builder works without it.
"""
import base64
import io

MODEL = 'claude-sonnet-5-5'
LONG_SIDE = 1568        # pixels sent; enough to read a plate's title

PROMPT = """This picture is a map from a Bible atlas{source}. Give its catalogue details.

title: the map's title as printed on it, in title case. If none is printed, a short descriptive title.
region: the area shown, in a few words (for example "Palestine", "Eastern Mediterranean", "Jerusalem").
period: the time the map depicts, in a few words (for example "Patriarchs", "Divided Kingdom, about 900 BC", \
"New Testament", "Physical map, no period").
keywords: up to eight words or short phrases someone would search for: peoples, empires, journeys, events, \
kind of map. Not the names of ordinary towns.

Use only what the picture shows. If it is not a map, say so in the title and leave the rest empty."""


class CatalogueError(Exception):
    """The details could not be found; the message is written for the person using the app."""


def identify(image, source=''):
    """image: a PIL image. source: the atlas it comes from, if known. -> dict(title, region, period, keywords)."""
    try:
        import anthropic
        from pydantic import BaseModel
    except ImportError as error:
        raise CatalogueError('The "anthropic" package is not installed. Run: pip install anthropic') from error

    class Details(BaseModel):
        title: str
        region: str
        period: str
        keywords: list[str]

    image = image.convert('RGB')
    image.thumbnail((LONG_SIDE, LONG_SIDE))
    data = io.BytesIO()
    image.save(data, 'JPEG', quality=85)
    try:
        response = anthropic.Anthropic().beta.messages.parse(
            model=MODEL,
            max_tokens=4000,
            output_config={'effort': 'low'},
            output_format=Details,
            # if the model declines a picture, the API tries Anthropic's recommended other model
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',
            messages=[{'role': 'user', 'content': [
                {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg',
                                             'data': base64.standard_b64encode(data.getvalue()).decode()}},
                {'type': 'text', 'text': PROMPT.format(source=f' ({source})' if source else '')},
            ]}],
        )
    except anthropic.AuthenticationError as error:
        raise CatalogueError('Claude did not accept the credentials. Set ANTHROPIC_API_KEY, or sign in with '
                             '"ant auth login".') from error
    except anthropic.PermissionDeniedError as error:
        raise CatalogueError(f'This account may not use {MODEL}: {error.message}') from error
    except anthropic.RateLimitError as error:
        raise CatalogueError('Claude is limiting requests from this account just now. Try again later.') from error
    except anthropic.APIStatusError as error:
        raise CatalogueError(f'Claude returned an error ({error.status_code}): {error.message}') from error
    except anthropic.APIConnectionError as error:
        raise CatalogueError('Could not reach Claude. Check the internet connection.') from error
    except TypeError as error:      # no credentials at all: the SDK cannot build its request
        raise CatalogueError('No Claude credentials found. Set ANTHROPIC_API_KEY, or sign in with '
                             '"ant auth login".') from error
    if response.stop_reason == 'refusal' or response.parsed_output is None:
        raise CatalogueError('Claude gave no details for this picture.')
    return response.parsed_output.model_dump()
