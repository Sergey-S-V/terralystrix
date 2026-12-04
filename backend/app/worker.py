import asyncio,logging,os
os.umask(0o002)
from .db import engine
from .installation import verify
from .shared_storage import prepare,probe
with engine.begin() as connection:verify(connection)
prepare();probe()
from .collection_progress import heartbeat
heartbeat()
from .jobs import queue

async def main():
    async def pulse():
        while True:
            try:await asyncio.to_thread(heartbeat)
            except Exception:logging.getLogger(__name__).exception('worker_heartbeat_failed')
            await asyncio.sleep(20)
    task=asyncio.create_task(pulse())
    try:
        async with queue.open_async():
            for job in await queue.job_manager.get_stalled_jobs(seconds_since_heartbeat=30):
                await queue.job_manager.retry_job(job)
            from .jobs import automatic_data
            await asyncio.to_thread(automatic_data,None)
            from .config import settings
            await queue.run_worker_async(concurrency=max(1,min(4,settings.preparation_concurrency)))
    finally:task.cancel()

if __name__=='__main__':
    logging.basicConfig(level=logging.INFO,format='%(asctime)s %(name)s %(levelname)s %(message)s')
    asyncio.run(main())
