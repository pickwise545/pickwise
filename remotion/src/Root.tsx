import React from 'react';
import {Composition, CalculateMetadataFunction} from 'remotion';
import {ProductDemo} from './ProductDemo';
import {defaultProductDemoProps, ProductDemoProps} from './types';

const FPS = 30;

const calculateMetadata: CalculateMetadataFunction<ProductDemoProps> = ({
  props,
}) => {
  // Allow up to 30s so product-led VO (dims / fit / best-for) is not capped at 12s.
  const durationInFrames = Math.max(
    60,
    Math.min(900, Number(props.durationInFrames) || 240),
  );
  return {
    durationInFrames,
    fps: FPS,
    width: 1080,
    height: 1920,
    props: {
      ...props,
      durationInFrames,
    },
  };
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="ProductDemo"
        component={ProductDemo}
        durationInFrames={defaultProductDemoProps.durationInFrames}
        fps={FPS}
        width={1080}
        height={1920}
        defaultProps={defaultProductDemoProps}
        calculateMetadata={calculateMetadata}
      />
    </>
  );
};
