import React from 'react';
import {
  AbsoluteFill,
  Img,
  OffthreadVideo,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {loadFont as loadDisplay} from '@remotion/google-fonts/Fraunces';
import {loadFont as loadSans} from '@remotion/google-fonts/DMSans';
import type {ProductDemoProps, PriceTier} from './types';

const {fontFamily: displayFont} = loadDisplay('normal', {
  weights: ['600', '700'],
  subsets: ['latin'],
  ignoreTooManyRequestsWarning: true,
});
const {fontFamily: sansFont} = loadSans('normal', {
  weights: ['500', '600', '700'],
  subsets: ['latin'],
  ignoreTooManyRequestsWarning: true,
});

const TIER_LABEL: Record<PriceTier, string> = {
  budget: 'Budget',
  mid: 'Mid',
  premium: 'Premium',
};

const TIER_COLOR: Record<PriceTier, string> = {
  budget: '#0f766e',
  mid: '#1d4ed8',
  premium: '#7c2d12',
};

const formatIn = (n: number | null): string => {
  if (n == null || Number.isNaN(n)) return '—';
  const rounded = Math.round(n * 10) / 10;
  return Number.isInteger(rounded) ? `${rounded}` : rounded.toFixed(1);
};

export const ProductDemo: React.FC<ProductDemoProps> = ({
  brand,
  name,
  priceTier,
  widthIn,
  depthIn,
  heightIn,
  fitNote,
  imageSrc,
  guideTitle,
  disclaimer,
  lifestyleClipSrc,
}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const hasLifestyle = Boolean(lifestyleClipSrc && lifestyleClipSrc.trim());
  // Remotion serves site public/ (see remotion.config.ts). Prefer staticFile
  // paths like demo-clips/….mp4 — absolute disk paths 404 on the studio server.
  const lifestyleSrc = (() => {
    const raw = (lifestyleClipSrc || '').trim();
    if (!raw) return '';
    if (/^https?:\/\//i.test(raw) || raw.startsWith('data:')) return raw;
    return staticFile(raw.replace(/^\//, ''));
  })();

  const titleIn = spring({frame, fps, config: {damping: 18, stiffness: 90}});
  const badgeIn = spring({
    frame: frame - 8,
    fps,
    config: {damping: 16, stiffness: 120},
  });
  const photoIn = spring({
    frame: frame - 4,
    fps,
    config: {damping: 20, stiffness: 80},
  });
  const specsIn = spring({
    frame: frame - 18,
    fps,
    config: {damping: 16, stiffness: 100},
  });
  const captionIn = spring({
    frame: frame - 28,
    fps,
    config: {damping: 18, stiffness: 90},
  });

  const zoom = interpolate(frame, [0, durationInFrames], [1.0, 1.14], {
    extrapolateRight: 'clamp',
  });
  const panY = interpolate(frame, [0, durationInFrames], [0, -36], {
    extrapolateRight: 'clamp',
  });

  const titleOpacity = interpolate(titleIn, [0, 1], [0, 1]);
  const titleY = interpolate(titleIn, [0, 1], [28, 0]);
  const badgeOpacity = interpolate(badgeIn, [0, 1], [0, 1]);
  const photoOpacity = interpolate(photoIn, [0, 1], [0, 1]);
  const specsOpacity = interpolate(specsIn, [0, 1], [0, 1]);
  const specsY = interpolate(specsIn, [0, 1], [40, 0]);
  const captionOpacity = interpolate(captionIn, [0, 1], [0, 1]);

  const title = `${brand} ${name}`.trim();
  const specs = [
    {label: 'W', value: `${formatIn(widthIn)} in`},
    {label: 'D', value: `${formatIn(depthIn)} in`},
    {label: 'H', value: `${formatIn(heightIn)} in`},
  ];

  return (
    <AbsoluteFill
      style={{
        background: hasLifestyle
          ? '#0f172a'
          : 'linear-gradient(165deg, #e8eef4 0%, #f7f9fb 42%, #dce5ee 100%)',
        fontFamily: sansFont,
        color: '#0f172a',
      }}
    >
      {hasLifestyle ? (
        <>
          <AbsoluteFill>
            <OffthreadVideo
              src={lifestyleSrc}
              style={{
                width: '100%',
                height: '100%',
                objectFit: 'cover',
              }}
              muted
            />
          </AbsoluteFill>
          {/* Readability scrims for overlays */}
          <AbsoluteFill
            style={{
              background:
                'linear-gradient(180deg, rgba(15,23,42,0.72) 0%, rgba(15,23,42,0.18) 28%, rgba(15,23,42,0.08) 55%, rgba(15,23,42,0.78) 100%)',
            }}
          />
        </>
      ) : (
        <>
          <AbsoluteFill
            style={{
              background:
                'radial-gradient(ellipse at 50% 18%, rgba(255,255,255,0.85) 0%, transparent 55%)',
            }}
          />
          <div
            style={{
              position: 'absolute',
              top: 420,
              left: 70,
              right: 70,
              height: 820,
              opacity: photoOpacity,
              overflow: 'hidden',
              borderRadius: 4,
              backgroundColor: '#ffffff',
              boxShadow: '0 18px 48px rgba(15, 23, 42, 0.12)',
            }}
          >
            <Img
              src={staticFile(imageSrc.replace(/^\//, ''))}
              style={{
                width: '100%',
                height: '100%',
                objectFit: 'contain',
                transform: `scale(${zoom}) translateY(${panY}px)`,
                transformOrigin: '50% 45%',
              }}
            />
          </div>
        </>
      )}

      {/* Guide kicker + title */}
      <div
        style={{
          position: 'absolute',
          top: 64,
          left: 64,
          right: 64,
          opacity: titleOpacity,
          transform: `translateY(${titleY}px)`,
          textAlign: 'center',
        }}
      >
        <div
          style={{
            fontSize: 26,
            letterSpacing: '0.14em',
            textTransform: 'uppercase',
            color: hasLifestyle ? '#cbd5e1' : '#475569',
            fontWeight: 600,
            marginBottom: 16,
          }}
        >
          PickWise · {guideTitle}
        </div>
        <div
          style={{
            fontFamily: displayFont,
            fontSize: hasLifestyle ? 48 : 54,
            lineHeight: 1.12,
            fontWeight: 650,
            color: hasLifestyle ? '#f8fafc' : '#0f172a',
          }}
        >
          {title}
        </div>
      </div>

      {/* Tier badge */}
      <div
        style={{
          position: 'absolute',
          top: hasLifestyle ? 280 : 320,
          left: 0,
          right: 0,
          display: 'flex',
          justifyContent: 'center',
          opacity: badgeOpacity,
        }}
      >
        <div
          style={{
            padding: '12px 32px',
            borderRadius: 8,
            backgroundColor: TIER_COLOR[priceTier],
            color: '#f8fafc',
            fontSize: 28,
            fontWeight: 700,
            letterSpacing: '0.08em',
            textTransform: 'uppercase',
          }}
        >
          {TIER_LABEL[priceTier]}
        </div>
      </div>

      {/* W × D × H callouts */}
      <div
        style={{
          position: 'absolute',
          top: hasLifestyle ? 1320 : 1280,
          left: 48,
          right: 48,
          display: 'flex',
          gap: 16,
          justifyContent: 'center',
          opacity: specsOpacity,
          transform: `translateY(${specsY}px)`,
        }}
      >
        {specs.map((spec) => (
          <div
            key={spec.label}
            style={{
              flex: 1,
              maxWidth: 280,
              backgroundColor: 'rgba(15, 23, 42, 0.88)',
              color: '#f8fafc',
              borderRadius: 10,
              padding: '18px 12px',
              textAlign: 'center',
            }}
          >
            <div
              style={{
                fontSize: 20,
                letterSpacing: '0.16em',
                color: '#94a3b8',
                marginBottom: 6,
                fontWeight: 600,
              }}
            >
              {spec.label}
            </div>
            <div
              style={{
                fontFamily: displayFont,
                fontSize: 36,
                fontWeight: 650,
              }}
            >
              {spec.value}
            </div>
          </div>
        ))}
      </div>

      {/* Fit caption */}
      <div
        style={{
          position: 'absolute',
          top: hasLifestyle ? 1500 : 1480,
          left: 72,
          right: 72,
          textAlign: 'center',
          opacity: captionOpacity,
          fontSize: 30,
          lineHeight: 1.35,
          color: hasLifestyle ? '#e2e8f0' : '#334155',
          fontWeight: 500,
        }}
      >
        {fitNote}
      </div>

      {/* Disclaimer + brand */}
      <div
        style={{
          position: 'absolute',
          left: 40,
          right: 40,
          bottom: 48,
          backgroundColor: 'rgba(15, 23, 42, 0.9)',
          borderRadius: 12,
          padding: '24px 32px 20px',
          textAlign: 'center',
        }}
      >
        <div
          style={{
            fontSize: 24,
            color: '#e2e8f0',
            lineHeight: 1.35,
            marginBottom: 12,
          }}
        >
          {disclaimer}
        </div>
        <div
          style={{
            fontFamily: displayFont,
            fontSize: 34,
            color: '#f8fafc',
            fontWeight: 650,
          }}
        >
          PickWise
        </div>
      </div>
    </AbsoluteFill>
  );
};
