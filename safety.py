"""Opens pages safely: public addresses only, GET requests only, no forms sent."""
import asyncio
import ipaddress
import re
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit
from weakref import WeakKeyDictionary

from playwright.async_api import TimeoutError as PageTimeout, async_playwright

NAT64 = ipaddress.ip_network("64:ff9b::/96")
VIEWPORT = {"width": 1280, "height": 800}
# Added to the browser's usual name, so site owners can tell who visited.
VISITOR_NAME = "OpenDoorAccessibilityTester/2.0 (+https://github.com/niha72019/Open-Door-2.0)"

# Some forms send with GET, so blocking other methods would not stop them.
BLOCK_FORMS = """(() => {
  const blocked = () => { window.__formBlocked = true; };
  window.addEventListener('submit', event => {
    event.preventDefault();
    event.stopImmediatePropagation();
    blocked();
  }, true);
  HTMLFormElement.prototype.submit = blocked;
  delete window.SharedWorker;
})()"""


class SiteError(Exception):
    """A problem with the chosen website, worded for the person using the page."""


class PastedPage:
    """HTML that someone pasted, to be tested instead of an address."""

    def __init__(self, html):
        self.html = html


def is_ours(page):
    """Whether this is a file of ours, and not a web address or a pasted page."""
    return not isinstance(page, PastedPage) and not str(page).startswith(("http://", "https://"))


def address_of(page):
    """What open_page needs to open a file, a web address or a pasted page."""
    return Path(page).resolve().as_uri() if is_ours(page) else page


PASTE_TIP = "If it’s your page, choose “Paste your page’s HTML” in Step 1 to test it anyway."
NO_ADDRESS = ("That address doesn’t exist: no website was found with that name. "
              "Check the spelling, or copy the link from your browser’s address bar.")
LOOKUP_FAILED = ("We couldn’t look up that address just now. "
                 "Check the spelling, then try again in a minute.")
PRIVATE = "That address is private or internal, so Open Door won’t open it."
TOO_SLOW = ("That website took too long to answer, so we stopped waiting. It may be busy or down. "
            f"Check that it opens in your own browser, then try again in a few minutes. {PASTE_TIP}")
REFUSED = ("That address exists, but no website is answering there. It may be down. "
           "Check that it opens in your own browser, then try again later.")
HUNG_UP = ("That website closed the connection without sending a page. It may be down, or it may block "
           f"automated testing. Check that it opens in your own browser. {PASTE_TIP}")
NOT_SECURE = ("We couldn’t make a secure connection to that website, because of a problem with its security "
              "certificate or settings. The site’s owner needs to fix this. " + PASTE_TIP)
REDIRECTS = ("That website keeps sending visitors round in a circle, so the page never opens. "
             "Try the link of a different page on the site.")
DOWNLOAD = "That link opens a file to download, not a web page. Try the link of a page instead."
OTHER_FAILURE = ("We couldn’t open that website, and we couldn’t tell why. "
                 f"Check that it opens in your own browser, then try again. {PASTE_TIP}")
ROBOT_CHECK = ("That website blocks automated testing: it showed a “prove you’re human” check instead of the page. "
               f"Open Door doesn’t try to get past these. {PASTE_TIP}")

# What Chrome calls each failure -> what to tell people
CHROME_ERRORS = [
    (("ERR_NAME_NOT_RESOLVED",), NO_ADDRESS),
    (("ERR_TIMED_OUT", "ERR_CONNECTION_TIMED_OUT"), TOO_SLOW),
    (("ERR_CONNECTION_REFUSED", "ERR_ADDRESS_UNREACHABLE"), REFUSED),
    (("ERR_CERT_", "ERR_SSL_", "ERR_BAD_SSL"), NOT_SECURE),
    (("ERR_TOO_MANY_REDIRECTS",), REDIRECTS),
    (("Download is starting", "ERR_ABORTED"), DOWNLOAD),
    (("ERR_CONNECTION_CLOSED", "ERR_CONNECTION_RESET", "ERR_EMPTY_RESPONSE", "ERR_HTTP2_"), HUNG_UP),
]


def status_problem(status):
    """Why a page with this HTTP status can't be tested, or None if it can."""
    if status < 400:
        return None
    if status == 401:
        return f"That page needs a password or sign-in (error 401), so Open Door can’t see it. {PASTE_TIP}"
    if status == 429:
        return ("That website is turning away automated visitors because it has had too many requests (error 429). "
                f"Wait a while before trying again. {PASTE_TIP}")
    if status == 403 or status >= 600:  # LinkedIn, for one, answers 999
        return f"That website blocks automated testing: it refused to show us the page (error {status}). {PASTE_TIP}"
    if status in (404, 410):
        return (f"The website is there, but that page isn’t (error {status}). "
                "Check the link, or try the site’s home page.")
    if status >= 500:
        return (f"That website has a problem of its own and answered with an error ({status}). "
                f"This isn’t about your link. Try again later. {PASTE_TIP}")
    return f"That website answered with an error ({status}) instead of a page. Check the link, or try another page."


# Titles used by the "are you a robot?" pages of Cloudflare, Amazon, Imperva and others.
# The whole title has to match, so an article called "Just a moment in time" is still tested.
ROBOT_TITLES = re.compile(
    r"(just a moment|attention required! \| cloudflare|checking your browser.*|one more step|robot check|"
    r"pardon our interruption|human verification|are you (a robot|human)\??|"
    r"(please )?verify(ing)? (that )?you are (a )?human|ddos-guard|security check(point)?)[\s.…]*", re.IGNORECASE)
# Other robot checks: a CAPTCHA on a page that has little else and asks if you are human.
ROBOT_PAGE = r"""() => {
  const text = document.body ? document.body.innerText : '';
  const captcha = document.querySelector('iframe[src*="captcha"], iframe[src*="challenges.cloudflare.com"], ' +
    'script[src*="captcha"], script[src*="challenges.cloudflare.com"], [id*="captcha" i], [class*="captcha" i]');
  const boxes = [...document.querySelectorAll('input, textarea, select')]
    .some(el => el.type !== 'hidden' && el.checkVisibility());
  return !!captcha && !boxes && text.length < 800 &&
    /(verify|confirm|prove|check|make sure)[^.]{0,60}(human|robot|your browser)|unusual traffic|not a robot/i.test(text);
}"""


async def is_robot_check(page, reply):
    headers = reply.headers if reply else {}
    if headers.get("cf-mitigated") == "challenge" or headers.get("x-amzn-waf-action") in ("captcha", "challenge"):
        return True
    try:
        return bool(ROBOT_TITLES.fullmatch((await page.title()).strip())) or await page.evaluate(ROBOT_PAGE)
    except Exception:
        return False  # the page moved on while we were looking


def is_public(address):
    ip = ipaddress.ip_address(address.split("%")[0])
    if ip.version == 6:
        ip = ip.ipv4_mapped or ip
    if ip.version == 6 and (ip.sixtofour or ip.teredo or ip in NAT64):
        return False  # these can wrap a private IPv4 address
    return ip.is_global and not ip.is_multicast


def public_addresses(host, port):
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as error:
        again = getattr(error, "errno", None) == socket.EAI_AGAIN
        raise SiteError(LOOKUP_FAILED if again else NO_ADDRESS) from None
    addresses = list(dict.fromkeys(entry[4][0] for entry in found))
    if not all(is_public(address) for address in addresses):
        raise SiteError(PRIVATE)
    return addresses


def check_link(link):
    """Return a full, safe link, or raise SiteError."""
    link = link.strip()
    if not re.match(r"[a-zA-Z][a-zA-Z0-9+.-]*://", link):
        link = "https://" + link
    try:
        parts = urlsplit(link)
        host, port = parts.hostname, parts.port
    except ValueError:
        host = port = None
    if host and parts.scheme not in ("http", "https"):
        raise SiteError("Only http and https links can be tested.")
    if not host or parts.username is not None or re.search(r"\s", link):
        raise SiteError("That doesn’t look like a website link. Try something like https://example.org")
    public_addresses(host, port or (443 if parts.scheme == "https" else 80))
    return link


# The browser reaches real sites only through this small proxy. It checks the
# address of every connection, which also covers redirects and DNS changes.
# Chrome only hears "403" or "tunnel failed", so the real reason goes in failures.
async def _proxy(reader, writer, failures):
    upstream = host = None
    try:
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
        first, *headers = head.decode("latin-1").rstrip("\r\n").split("\r\n")
        method, target, _ = first.split(" ")
        parts = urlsplit("//" + target if method == "CONNECT" else target)
        if method not in ("CONNECT", "GET"):
            raise SiteError("Only GET is allowed.")
        port, host = parts.port or 80, parts.hostname
        addresses = await asyncio.to_thread(public_addresses, host, port)
        source, upstream = await _connect(addresses, port)
        if method == "CONNECT":
            writer.write(b"HTTP/1.1 200 OK\r\n\r\n")
        else:
            path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
            kept = [h for h in headers if not h.lower().startswith(("connection:", "proxy-"))]
            request = [f"GET {path} HTTP/1.1", *kept, "Connection: close", "", ""]
            upstream.write("\r\n".join(request).encode("latin-1"))
        copies = [asyncio.create_task(_copy(reader, upstream)), asyncio.create_task(_copy(source, writer))]
        await asyncio.wait(copies, return_when=asyncio.FIRST_COMPLETED)
        for copy in copies:
            copy.cancel()
    except (SiteError, ValueError, OSError, asyncio.IncompleteReadError, asyncio.LimitOverrunError) as error:
        if not upstream:
            if host:
                failures[host] = (str(error) if isinstance(error, SiteError)
                                  else TOO_SLOW if isinstance(error, TimeoutError) else REFUSED)
            writer.write(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
    finally:
        for stream in (writer, upstream):
            if stream:
                stream.close()


async def _connect(addresses, port):
    slow = False
    for address in addresses:
        try:
            return await asyncio.wait_for(asyncio.open_connection(address, port), 8)
        except OSError as error:
            slow = slow or isinstance(error, TimeoutError)
    raise (TimeoutError if slow else OSError)("No address answered")


async def _copy(source, target):
    try:
        while data := await source.read(65536):
            target.write(data)
            await target.drain()
    except OSError:
        pass


async def _only_get(route):
    allowed = route.request.method == "GET" and route.request.url.startswith(("http://", "https://"))
    await (route.continue_() if allowed else route.abort("blockedbyclient"))


async def finish_first(work, on_cancel=None):
    """Run work to its end even if the test is stopped meanwhile, then stop.

    on_cancel is called at once when the test is stopped, so work can end early.
    """
    task = asyncio.ensure_future(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if on_cancel:
            on_cancel()
        await asyncio.wait([task])
        raise


@asynccontextmanager
async def _launch(**options):
    # Interrupting Playwright while it starts or closes makes it hang.
    opened = []

    async def start():
        opened.append(await async_playwright().start())
        opened.append(await opened[0].chromium.launch(**options))
        chrome = await opened[1].new_browser_cdp_session()
        opened.append(f"{(await chrome.send('Browser.getVersion'))['userAgent']} {VISITOR_NAME}")

    async def close():
        if len(opened) >= 2:
            await opened[1].close()
        if opened:
            await opened[0].stop()

    try:
        await finish_first(start())
        yield opened[1], opened[2]
    finally:
        await finish_first(close())


_failures = WeakKeyDictionary()  # browser context -> why its proxy could not reach each host


@asynccontextmanager
async def open_browser(real_site=False, show=False, bypass_csp=False, viewport=VIEWPORT, zoom=1):
    """Yield a fresh browser context, locked down when the site is not ours.

    A zoom of 2 with half the usual viewport looks exactly like browser zoom at 200%.
    """
    options = {"headless": not show, "slow_mo": 300 if show else 0}
    size = {"viewport": viewport, "device_scale_factor": zoom}
    if not real_site:
        async with _launch(**options) as (browser, name):
            yield await browser.new_context(**size, user_agent=name)
        return

    failures = {}
    proxy = await asyncio.start_server(lambda reader, writer: _proxy(reader, writer, failures), "127.0.0.1", 0)
    port = proxy.sockets[0].getsockname()[1]
    try:
        async with _launch(
            **options,
            # <-loopback> stops Chrome skipping the proxy for local addresses.
            proxy={"server": f"http://127.0.0.1:{port}", "bypass": "<-loopback>"},
            args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
        ) as (browser, name):
            context = await browser.new_context(
                **size, user_agent=name, service_workers="block", accept_downloads=False, bypass_csp=bypass_csp
            )
            _failures[context] = failures
            await context.add_init_script(BLOCK_FORMS)
            await context.route("**/*", _only_get)
            await context.route_web_socket("**/*", lambda socket: socket.close())
            yield context
            await context.unroute_all(behavior="ignoreErrors")
    finally:
        proxy.close()


# set_content rewrites the tab's document, which removes the listener that stops forms. So
# the pasted page starts with a script that puts it back before anything else can run. It
# goes after the doctype, because a page with anything before that is drawn differently.
DOCTYPE = re.compile(r"(\s|\ufeff|<!--.*?-->)*<!doctype[^>]*>", re.IGNORECASE | re.DOTALL)


async def _load_pasted(page, html):
    """Put pasted HTML into an empty tab, with the same safety rules as a website."""
    doctype = DOCTYPE.match(html)
    start = doctype.end() if doctype else 0
    guard = f"<script>{BLOCK_FORMS};document.currentScript.remove()</script>"
    try:
        await page.set_content(html[:start] + guard + html[start:], wait_until="domcontentloaded", timeout=25000)
    except PageTimeout:
        raise SiteError("Your pasted page took too long to load. Try again without its largest scripts.") from None
    except Exception as error:
        print("Could not load the pasted page:", str(error).splitlines()[0])
        raise SiteError("We couldn’t load your pasted page. Check that you copied all of its HTML.") from None


async def _load_address(context, page, address):
    visited = [address]  # the last one is where any redirects led

    def note(request):
        if request.is_navigation_request() and request.frame == page.main_frame:
            visited.append(request.url)

    page.on("request", note)
    reply = problem = None
    try:
        reply = await page.goto(address, wait_until="domcontentloaded", timeout=25000)
    except PageTimeout:
        problem = TOO_SLOW
    except Exception as error:
        reason = str(error).splitlines()[0]
        print("Could not open the site:", reason)
        problem = next((words for names, words in CHROME_ERRORS if any(name in reason for name in names)),
                       OTHER_FAILURE)
    page.remove_listener("request", note)
    # Our own proxy knows best why a site could not be reached.
    refused = _failures.get(context, {}).get(urlsplit(visited[-1]).hostname)
    if refused and (problem or reply and reply.status == 403):
        raise SiteError(refused)
    if problem:
        raise SiteError(problem)
    return reply


async def open_page(context, address):
    """Open an address or a pasted page in a new tab, or raise SiteError with a friendly reason."""
    page = await context.new_page()
    reply = None
    if isinstance(address, PastedPage):
        await _load_pasted(page, address.html)
    else:
        reply = await _load_address(context, page, address)
        problem = status_problem(reply.status) if reply else None
        if problem:
            raise SiteError(ROBOT_CHECK if await is_robot_check(page, reply) else problem)
    try:
        await page.wait_for_load_state("load", timeout=6000)
    except Exception:
        pass  # slow adverts or trackers should not stop the test
    if isinstance(address, PastedPage) and page.url != "about:blank":
        raise SiteError("Your pasted page sends visitors straight to another address, so we couldn’t test it here. "
                        "Remove that redirect, or paste the link of the page it goes to.")
    # Some robot checks claim to be a normal page.
    if reply and address.startswith("http") and await is_robot_check(page, reply):
        raise SiteError(ROBOT_CHECK)
    return page
