import asyncio

from app.admission import AdmissionController


def test_admission_rejects_over_limit_and_releases_capacity() -> None:
    async def scenario() -> None:
        admission = AdmissionController(limit=1)

        assert await admission.try_acquire()
        assert not await admission.try_acquire()
        await admission.release()
        assert await admission.try_acquire()
        await admission.release()

    asyncio.run(scenario())
