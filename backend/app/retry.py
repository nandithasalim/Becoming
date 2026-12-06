import asyncio
import random
import logging
log = logging.getLogger(__name__)


async def retry(func, *args, max_attempts=3, backoff=0.5, should_retry=lambda e: True,
                wait_hint=lambda e: None, **kwargs):
    """Call func; on a retryable error wait and try again.
    wait_hint(e) can return how long the server asked us to wait (e.g. a 429 "retry in 37s");
    otherwise we use exponential backoff with jitter."""
    for i in range(max_attempts):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            if i < max_attempts - 1 and should_retry(e):
                hinted = wait_hint(e)
                wait = hinted if hinted is not None else backoff * 2 ** i + random.uniform(0, 0.3)
                log.warning("attempt %s failed (%s), retrying in %.1fs", i + 1, str(e)[:120], wait)
                await asyncio.sleep(wait)
            else:
                raise
