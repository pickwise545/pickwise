import React from 'react';
import {
  AbsoluteFill,
  Img,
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
}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();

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
    frame: frame - 28,
    fps,
    config: {damping: 16, stiffness: 100},
  });
  const captionIn = spring({
    frame: frame - 48,
    fps,
    config: {damping: 18, stiffness: 90},
  });

  // Slow Ken Burns on the product still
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
        background:
          'linear-gradient(165deg, #e8eef4 0%, #f7f9fb 42%, #dce5ee 100%)',
        fontFamily: sansFont,
        color: '#0f172a',
      }}
    >
      {/* Soft atmospheric wash */}
      <AbsoluteFill
        style={{
          background:
            'radial-gradient(ellipse at 50% 18%, rgba(255,255,255,0.85) 0%, transparent 55%)',
        }}
      />

      {/* Guide kicker */}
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
            fontSize: 28,
            letterSpacing: '0.14em',
            textTransform: 'uppercase',
            color: '#475569',
            fontWeight: 600,
            marginBottom: 18,
          }}
        >
          PickWise · {guideTitle}
        </div>
        <div
          style={{
            fontFamily: displayFont,
            fontSize: 54,
            lineHeight: 1.12,
            fontWeight: 650,
            color: '#0f172a',
          }}
        >
          {title}
        </div>
      </div>

      {/* Tier badge */}
      <div
        style={{
          position: 'absolute',
          top: 320,
          left: 0,
          right: 0,
          display: 'flex',
          justifyContent: 'center',
          opacity: badgeOpacity,
        }}
      >
        <div
          style={{
            padding: '14px 36px',
            borderRadius: 8,
            backgroundColor: TIER_COLOR[priceTier],
            color: '#f8fafc',
            fontSize: 30,
            fontWeight: 700,
            letterSpacing: '0.08em',
            textTransform: 'uppercase',
          }}
        >
          {TIER_LABEL[priceTier]}
        </div>
      </div>

      {/* Product still with zoom/pan */}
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

      {/* W × D × H callouts */}
      <div
        style={{
          position: 'absolute',
          top: 1280,
          left: 64,
          right: 64,
          display: 'flex',
          gap: 20,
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
              backgroundColor: 'rgba(15, 23, 42, 0.92)',
              color: '#f8fafc',
              borderRadius: 10,
              padding: '22px 16px',
              textAlign: 'center',
            }}
          >
            <div
              style={{
                fontSize: 22,
                letterSpacing: '0.16em',
                color: '#94a3b8',
                marginBottom: 8,
                fontWeight: 600,
              }}
            >
              {spec.label}
            </div>
            <div
              style={{
                fontFamily: displayFont,
                fontSize: 40,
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
          top: 1480,
          left: 80,
          right: 80,
          textAlign: 'center',
          opacity: captionOpacity,
          fontSize: 34,
          lineHeight: 1.35,
          color: '#334155',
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
          backgroundColor: 'rgba(15, 23, 42, 0.88)',
          borderRadius: 12,
          padding: '28px 36px 24px',
          textAlign: 'center',
        }}
      >
        <div
          style={{
            fontSize: 26,
            color: '#e2e8f0',
            lineHeight: 1.35,
            marginBottom: 14,
          }}
        >
          {disclaimer}
        </div>
        <div
          style={{
            fontFamily: displayFont,
            fontSize: 36,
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
