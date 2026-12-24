/** A device on a USB or serial port of this computer, read by the browser (Web Serial: Chrome, Edge, ChromeOS). The browser
 * asks which port; nothing is written to it. */
interface Port { open(o: { baudRate: number }): Promise<void>; close(): Promise<void>; readable: ReadableStream<Uint8Array> | null }
interface Serial { requestPort(): Promise<Port> }
const serial = () => (navigator as Navigator & { serial?: Serial }).serial;
export const canCable = () => serial() !== undefined;
export interface Cable { close: () => void }

export async function cable(url: string, kinds: string[], baud: number, hello: object, ended: (why: string | null) => void): Promise<Cable> {
  const port = await serial()!.requestPort();
  await port.open({ baudRate: baud });
  const socket = new WebSocket(url, kinds), reader = port.readable!.getReader();
  let over = false;
  const stop = (why: string | null) => {
    if (over) return;
    over = true;
    socket.close();
    void reader.cancel().catch(() => undefined).then(() => { reader.releaseLock(); return port.close(); }).catch(() => undefined);
    ended(why);
  };
  socket.onclose = (e) => stop(e.reason || null);
  await new Promise<void>((done, fail) => { socket.onopen = () => done(); socket.onerror = () => { fail(new Error("no connection: is the code still good?")); }; }).catch((e: Error) => { stop(null); throw e; });
  socket.send(JSON.stringify(hello));
  void (async () => {
    for (;;) {
      const { value, done } = await reader.read();
      if (done || over) break;
      if (value) socket.send(value);
    }
    stop(null);
  })().catch((e: Error) => stop(e.message));
  return { close: () => stop(null) };
}
