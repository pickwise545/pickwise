import React from 'react';
import {Composition, CalculateMetadataFunction} from 'remotion';
import {ProductDemo} from './ProductDemo';
import {defaultProductDemoProps, ProductDemoProps} from './types';

const FPS = 30;

const calculateMetadata: CalculateMetadataFunction<ProductDemoProps> = ({
  props,
}) => {
  const durationInFrames = Math.max(
    60,
    Math.min(360, Number(props.durationInFrames) || 240),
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
