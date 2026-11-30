import React from "react";
import { Composition } from "remotion";
import { Editorial, TOTAL } from "./Editorial";

export const RemotionRoot: React.FC = () => (
  <Composition id="Burn400" component={Editorial} durationInFrames={TOTAL} fps={30} width={1080} height={1920} />
);
