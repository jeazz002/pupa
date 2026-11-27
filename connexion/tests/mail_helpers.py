from urllib.parse import parse_qs, urlparse

MAILBOX = []


def last_token():
    return parse_qs(urlparse(MAILBOX[-1]['url']).fragment)['verify'][0]
