// A minimal Remotion composition for CueCut. The page imports this module and plays `component` live in
// @remotion/player with the props from props.json; edit either file and the open page updates in place.
import React from 'react';
import {AbsoluteFill, Html5Audio, Sequence, interpolate, staticFile, useCurrentFrame} from 'remotion';

type Card = {text: string; from: number; seconds: number; color: string};
type Props = {title: string; audio?: string; cards: Card[]};

export const fps = 30;
export const width = 1280;
export const height = 720;
export const durationInFrames = (p: Props) =>
  Math.max(fps, ...p.cards.map((c) => Math.round((c.from + c.seconds) * fps)));

const CardView: React.FC<{card: Card}> = ({card}) => {
  const f = useCurrentFrame();
  const opacity = interpolate(f, [0, 8], [0, 1], {extrapolateRight: 'clamp'});
  const y = interpolate(f, [0, 12], [24, 0], {extrapolateRight: 'clamp'});
  return (
    <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center', padding: 80}}>
      <div style={{opacity, transform: `translateY(${y}px)`, fontSize: 54, fontWeight: 600, color: '#fff',
        textAlign: 'center', fontFamily: 'system-ui, sans-serif', borderLeft: `10px solid ${card.color}`, paddingLeft: 32}}>
        {card.text}
      </div>
    </AbsoluteFill>
  );
};

export const component: React.FC<Props> = ({title, audio, cards}) => (
  <AbsoluteFill style={{background: 'linear-gradient(135deg, #1b2233, #0d1017)'}}>
    <div style={{position: 'absolute', top: 36, left: 48, color: '#8b939c', fontSize: 24, fontFamily: 'system-ui'}}>{title}</div>
    {cards.map((c, i) => (
      <Sequence key={i} from={Math.round(c.from * fps)} durationInFrames={Math.round(c.seconds * fps)}>
        <CardView card={c} />
      </Sequence>
    ))}
    {audio ? <Html5Audio src={staticFile(audio)} /> : null}
  </AbsoluteFill>
);
