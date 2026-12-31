import asyncio
import subprocess
import threading


async def work(n):
    await asyncio.sleep(0)
    return n * 2


async def main():
    return await asyncio.gather(work(1), work(2))

print(asyncio.run(main()))
done = []
t = threading.Thread(target=lambda: done.append(1))
t.start()
t.join()
print(done, subprocess.run(['echo', 'child'], capture_output=True, text=True).stdout.strip())


def fact(n):
    return 1 if n < 2 else n * fact(n - 1)
print(fact(5))
