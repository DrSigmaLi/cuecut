// Bundled by cuecut/remotion.py with the user's entry module in place of the placeholder below.
// It mounts the composition in @remotion/player and gives the page the same small player interface a <video> has.
import React from 'react';
import {createRoot} from 'react-dom/client';
import {Player, type PlayerRef} from '@remotion/player';
import * as entry from '__CUECUT_USER_ENTRY__';

type Entry = {
  component: React.ComponentType<any>;
  fps: number;
  width: number;
  height: number;
  durationInFrames: number | ((props: any) => number);
};
const E = entry as unknown as Entry;

export async function mount(host: HTMLElement, initialProps: Record<string, unknown>) {
  for (const k of ['component', 'fps', 'width', 'height', 'durationInFrames'] as const) {
    if (E[k] == null) throw new Error(`the Remotion entry must export ${k}`);
  }
  const ref = React.createRef<PlayerRef>();
  const root = createRoot(host);
  let props = initialProps;
  let rate = 1;
  const frames = () => Math.max(1, Math.round(typeof E.durationInFrames === 'function' ? E.durationInFrames(props) : E.durationInFrames));
  const render = () =>
    root.render(
      <Player
        ref={ref}
        component={E.component}
        inputProps={props}
        durationInFrames={frames()}
        fps={E.fps}
        compositionWidth={E.width}
        compositionHeight={E.height}
        playbackRate={rate}
        style={{width: '100%', height: '100%'}}
        acknowledgeRemotionLicense
      />,
    );
  render();
  // wait for the ref
  for (let i = 0; i < 100 && !ref.current; i++) await new Promise((r) => setTimeout(r, 20));
  const p = () => ref.current;
  return {
    duration: () => frames() / E.fps,
    time: () => (p()?.getCurrentFrame() ?? 0) / E.fps,
    seek: (s: number) => p()?.seekTo(Math.max(0, Math.min(frames() - 1, Math.round(s * E.fps)))),
    play: () => p()?.play(),
    pause: () => p()?.pause(),
    playing: () => !!p()?.isPlaying(),
    setRate: (r: number) => { rate = r; render(); },
    setProps: (next: Record<string, unknown>) => {
      const frame = p()?.getCurrentFrame() ?? 0;
      props = next;
      render();
      setTimeout(() => p()?.seekTo(Math.min(frame, frames() - 1)), 0);
    },
    onReady: (fn: () => void) => setTimeout(fn, 0),
    destroy: () => root.unmount(),
    prompter: null,
  };
}
