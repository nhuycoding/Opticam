import { useEffect, useRef } from 'react';
import { useFrame, useThree } from '@react-three/fiber';
import {
  DataTexture, DepthTexture, DoubleSide, FloatType, HalfFloatType, LinearFilter, Matrix4, MeshDepthMaterial, NearestFilter,
  Quaternion, RGBAFormat, ShaderMaterial, UnsignedIntType, Vector2, Vector3, WebGLRenderTarget,
  type Object3D, type PerspectiveCamera, type Scene, type WebGLRenderer
} from 'three';
import { FullScreenQuad } from 'three/examples/jsm/postprocessing/Pass.js';
import type { Camera, Layout, Person } from '../../types';
import { cameraImageSettings, observationUniforms, visibilityAtlasSize } from './cameraVisibility';
import { createObservationMaterials } from './ObservationMaterials';
import { DORI_MIN } from '../../core/optics';

const fragmentShader = /* glsl */`
  varying vec2 vUv;
  uniform sampler2D colorMap;
  uniform sampler2D depthMap;
  uniform vec2 resolution;
  uniform mat4 inverseProjection;
  uniform mat4 cameraWorld;
  uniform bool combinedView;
  uniform float povPpmScale;
  uniform float ppmReference;

  vec3 worldAt(vec2 uv, float depth) {
    vec4 position = inverseProjection * vec4(uv * 2.0 - 1.0, depth * 2.0 - 1.0, 1.0);
    return (cameraWorld * vec4(position.xyz / position.w, 1.0)).xyz;
  }
  void main() {
    vec4 current = texture2D(colorMap, vUv);
    float depth = texture2D(depthMap, vUv).r;
    // The visibility mask was already evaluated on the physical geometry.
    // Pixel blocks must never extend or move its black boundaries.
    if (combinedView && (current.a <= 0.001 || depth >= 0.999999)) {
      gl_FragColor = vec4(0.0, 0.0, 0.0, 1.0);
      return;
    }
    vec3 world = worldAt(vUv, depth);
    float distance = length(world - cameraWorld[3].xyz);
    float encodedPpm = clamp((current.a - 0.5) * 2.0, 0.0, 0.9999);
    float ppm = combinedView ? ppmReference * encodedPpm / max(0.0001, 1.0 - encodedPpm)
      : povPpmScale / max(0.001, distance);
    // One source-camera pixel spans 1/PPM metres. Convert that physical pitch
    // to the overview/POV display scale, including viewport size and zoom.
    float viewDepth = abs(dot(world - cameraWorld[3].xyz, cameraWorld[2].xyz));
    float metresPerDisplayPixel = 2.0 * viewDepth * inverseProjection[1][1] / resolution.y;
    float block = clamp(floor(1.0 / max(0.000001, ppm * metresPerDisplayPixel) + 0.5), 1.0, max(resolution.x, resolution.y));
    vec2 pixelUv = clamp((floor(vUv * resolution / block) + 0.5) * block / resolution,
      0.5 / resolution, vec2(1.0) - 0.5 / resolution);
    vec4 sampleColor = texture2D(colorMap, pixelUv);
    float sampleDepth = texture2D(depthMap, pixelUv).r;
    vec3 sampleWorld = worldAt(pixelUv, sampleDepth);
    vec3 normal = normalize(cross(dFdx(world), dFdy(world)));
    float planeDistance = abs(dot(sampleWorld - world, normal));
    float tolerance = max(0.012, distance * 0.001);
    if (planeDistance > tolerance || (depth < 0.999999 && sampleDepth >= 0.999999)
      || (combinedView && sampleColor.a <= 0.001)) sampleColor = current;
    gl_FragColor = vec4(sampleColor.rgb, 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
  }
`;

export type ObservationProgress = { pct: number; label: string } | null;

export function createCameraImagePipeline(gl: WebGLRenderer, count: number) {
  const target = new WebGLRenderTarget(1, 1, { type: HalfFloatType, minFilter: LinearFilter, magFilter: LinearFilter });
  target.depthTexture = new DepthTexture(1, 1, UnsignedIntType);
  const atlasSize = visibilityAtlasSize(count, gl.capabilities.maxTextureSize);
  const atlas = new WebGLRenderTarget(atlasSize.width, atlasSize.height, { minFilter: NearestFilter, magFilter: NearestFilter });
  atlas.depthTexture = new DepthTexture(atlasSize.width, atlasSize.height, UnsignedIntType);
  const dataRows = Math.max(1, count);
  const cameraDataBuffer = new Float32Array(dataRows * 10 * 4);
  const cameraData = new DataTexture(cameraDataBuffer, 10, dataRows, RGBAFormat, FloatType);
  cameraData.minFilter = NearestFilter;
  cameraData.magFilter = NearestFilter;
  const depthMaterial = new MeshDepthMaterial({ side: DoubleSide, colorWrite: false });
  const material = new ShaderMaterial({
    depthTest: false, depthWrite: false,
    uniforms: {
      colorMap: { value: target.texture }, depthMap: { value: target.depthTexture }, observationDepth: { value: atlas.depthTexture },
      observationCameraData: { value: cameraData }, observationDataRows: { value: dataRows },
      resolution: { value: new Vector2(1, 1) }, atlasTexel: { value: new Vector2(1 / atlasSize.width, 1 / atlasSize.height) },
      inverseProjection: { value: new Matrix4() }, cameraWorld: { value: new Matrix4() },
      observationCount: { value: count }, combinedView: { value: false }, povPpmScale: { value: 1 }, ppmReference: { value: DORI_MIN.identification }
    },
    vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }',
    fragmentShader
  });
  const quad = new FullScreenQuad(material);
  const observationMaterials = createObservationMaterials(material.uniforms);
  return {
    target, atlas, atlasSize, cameraData, cameraDataBuffer, depthMaterial, material, quad, observationMaterials,
    dirty: true, capturedCount: 0, ready: false, syncNeeded: true, precompiled: false,
    fullWidth: 1, fullHeight: 1, activeScaleCap: 1600,
    dispose() { observationMaterials.dispose(); cameraData.dispose(); target.dispose(); atlas.dispose(); depthMaterial.dispose(); material.dispose(); quad.dispose(); }
  };
}

type Pipeline = ReturnType<typeof createCameraImagePipeline>;

/** Capture every physical wall, including walls hidden by the overview cutaway. */
function updateVisibilityAtlas(gl: WebGLRenderer, scene: Scene, layout: Layout, pipeline: Pipeline, startIdx = 0, endIdx?: number) {
  const { atlas, atlasSize, material } = pipeline;
  const walls: { object: Object3D; visible: boolean }[] = [];
  const hiddenOverlays: { object: Object3D; visible: boolean }[] = [];
  scene.traverse(object => {
    if (object.userData.observationWall) {
      walls.push({ object, visible: object.visible }); object.visible = true;
    } else if ('isMesh' in object && (object as { isMesh?: boolean }).isMesh) {
      const mat = (object as { material?: unknown }).material;
      const mats = Array.isArray(mat) ? mat : [mat];
      if (object.userData.observationSkipDepth || mats.some((m: any) => m && m.transparent && m.depthWrite === false)) {
        if (object.visible) {
          hiddenOverlays.push({ object, visible: true });
          object.visible = false;
        }
      }
    }
  });
  const override = scene.overrideMaterial, background = scene.background;
  const shadowUpdate = gl.shadowMap.autoUpdate, shadowNeedsUpdate = gl.shadowMap.needsUpdate;
  const limit = layout.cameras.length;
  const stopIdx = Math.min(limit, endIdx ?? limit);
  try {
    scene.overrideMaterial = pipeline.depthMaterial; scene.background = null;
    gl.shadowMap.autoUpdate = false; gl.shadowMap.needsUpdate = false;
    const buf = pipeline.cameraDataBuffer;
    for (let index = startIdx; index < stopIdx; index++) {
      const camera = layout.cameras[index];
      const observation = observationUniforms(camera, layout);
      const x = index % atlasSize.columns * atlasSize.tile;
      const y = Math.floor(index / atlasSize.columns) * atlasSize.tile;
      const e = observation.matrix.elements;
      const rx2 = e[0] * e[0] + e[4] * e[4] + e[8] * e[8] || 1;
      const ry2 = e[1] * e[1] + e[5] * e[5] + e[9] * e[9] || 1;
      const base = index * 40;
      for (let k = 0; k < 16; k++) buf[base + k] = e[k];
      buf[base + 16] = observation.positionRange.x;
      buf[base + 17] = observation.positionRange.y;
      buf[base + 18] = observation.positionRange.z;
      buf[base + 19] = observation.positionRange.w;
      buf[base + 20] = observation.image.x;
      buf[base + 21] = observation.image.y;
      buf[base + 22] = observation.image.z;
      buf[base + 23] = observation.image.w;
      buf[base + 24] = x / atlas.width;
      buf[base + 25] = y / atlas.height;
      buf[base + 26] = atlasSize.tile / atlas.width;
      buf[base + 27] = atlasSize.tile / atlas.height;
      buf[base + 28] = e[0] / rx2;
      buf[base + 29] = e[4] / rx2;
      buf[base + 30] = e[8] / rx2;
      buf[base + 31] = 0;
      buf[base + 32] = e[1] / ry2;
      buf[base + 33] = e[5] / ry2;
      buf[base + 34] = e[9] / ry2;
      buf[base + 35] = 0;
      buf[base + 36] = e[3];
      buf[base + 37] = e[7];
      buf[base + 38] = e[11];
      buf[base + 39] = 0;
      atlas.viewport.set(x, y, atlasSize.tile, atlasSize.tile);
      atlas.scissor.copy(atlas.viewport); atlas.scissorTest = true;
      gl.setRenderTarget(atlas); gl.clear(); gl.render(scene, observation.lens);
    }
    if (stopIdx > startIdx) pipeline.cameraData.needsUpdate = true;
    pipeline.capturedCount = stopIdx;
    pipeline.dirty = stopIdx < limit;
  } finally {
    scene.overrideMaterial = override; scene.background = background;
    gl.shadowMap.autoUpdate = shadowUpdate; gl.shadowMap.needsUpdate = shadowNeedsUpdate;
    walls.forEach(({ object, visible }) => { object.visible = visible; });
    hiddenOverlays.forEach(({ object, visible }) => { object.visible = visible; });
  }
}

export function renderCameraImage(gl: WebGLRenderer, scene: Scene, camera: PerspectiveCamera, pipeline: Pipeline, layout: Layout, cameraView: Camera | null, skipSync = false) {
  const previous = gl.getRenderTarget();
  try {
    if (cameraView) {
      pipeline.observationMaterials.dispose();
      pipeline.syncNeeded = true;
      pipeline.precompiled = false;
    } else {
      if (!skipSync || pipeline.syncNeeded) {
        pipeline.observationMaterials.sync(scene);
        pipeline.syncNeeded = false;
      }
      if (pipeline.dirty) updateVisibilityAtlas(gl, scene, layout, pipeline);
      if (!pipeline.precompiled) {
        pipeline.precompiled = true;
        const compiler = (gl as WebGLRenderer & { compile?: (s: Scene, c: PerspectiveCamera) => void }).compile;
        if (typeof compiler === 'function') {
          gl.setRenderTarget(pipeline.target);
          compiler.call(gl, scene, camera);
        }
      }
    }
    camera.updateMatrixWorld();
    const uniforms = pipeline.material.uniforms;
    uniforms.combinedView.value = !cameraView;
    uniforms.inverseProjection.value.copy(camera.projectionMatrixInverse);
    uniforms.cameraWorld.value.copy(camera.matrixWorld);
    if (cameraView) {
      const settings = cameraImageSettings(cameraView);
      uniforms.povPpmScale.value = settings.ppmScale;
    }
    gl.setRenderTarget(pipeline.target); gl.clear(); gl.render(scene, camera);
    gl.setRenderTarget(previous); pipeline.quad.render(gl);
  } finally { gl.setRenderTarget(previous); }
}

/** Depth-tested visible surfaces and fixed distance pixelation, rendered on demand. */
export function CameraImageEffect({ layout, people, cameraView, hidden = false, warmupStage = 7, onProgress }: {
  layout: Layout; people: Person[]; cameraView: Camera | null; hidden?: boolean; warmupStage?: number; onProgress?: (progress: ObservationProgress) => void;
}) {
  const { gl, size, viewport, invalidate } = useThree();
  const pipeline = useRef<Pipeline | null>(null);
  const progressRef = useRef(onProgress);
  progressRef.current = onProgress;
  const count = cameraView ? 0 : layout.cameras.length;
  const lastCamPos = useRef(new Vector3(NaN, NaN, NaN));
  const lastCamQuat = useRef(new Quaternion(0, 0, 0, 1));
  const movingFrames = useRef(0);
  const settleTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const applyTargetResolution = (cur: Pipeline, maxDim: number) => {
    const buffer = gl.getDrawingBufferSize(new Vector2());
    const scale = Math.min(1, maxDim / Math.max(1, buffer.x, buffer.y));
    const width = Math.max(1, Math.round(buffer.x * scale));
    const height = Math.max(1, Math.round(buffer.y * scale));
    if (cur.activeScaleCap !== maxDim || cur.target.width !== width || cur.target.height !== height) {
      cur.activeScaleCap = maxDim;
      cur.target.setSize(width, height);
      cur.material.uniforms.resolution.value.set(width, height);
    }
    if (maxDim >= 1600) {
      cur.fullWidth = width;
      cur.fullHeight = height;
    }
  };

  useEffect(() => {
    if (!gl.extensions.has('EXT_color_buffer_float')) {
      progressRef.current?.(null);
      return;
    }
    const current = createCameraImagePipeline(gl, count);
    pipeline.current = current; invalidate();
    return () => {
      if (settleTimer.current !== null) {
        clearTimeout(settleTimer.current);
        settleTimer.current = null;
      }
      pipeline.current = null;
      current.dispose();
      progressRef.current?.(null);
      invalidate();
    };
  }, [gl, count, invalidate]);
  useEffect(() => {
    const current = pipeline.current;
    if (!current) return;
    applyTargetResolution(current, 1600);
    invalidate();
  }, [gl, size.width, size.height, viewport.dpr, count, invalidate]);
  useEffect(() => {
    if (pipeline.current) {
      pipeline.current.syncNeeded = true;
    }
  });
  useEffect(() => {
    if (pipeline.current) {
      pipeline.current.dirty = true;
      pipeline.current.capturedCount = 0;
      pipeline.current.ready = false;
      pipeline.current.syncNeeded = true;
      pipeline.current.precompiled = false;
    }
    movingFrames.current = 0;
    lastCamPos.current.set(NaN, NaN, NaN);
    if (!cameraView && count > 0) {
      progressRef.current?.({ pct: 12, label: `Đang tính vùng quan sát 0/${count} camera…` });
    } else {
      progressRef.current?.(null);
    }
    invalidate();
  }, [layout.cameras, layout.obstacles, layout.widthM, layout.heightM, layout.floorPolygon, layout.ceilingHeight, people, cameraView, count, warmupStage, invalidate]);
  useEffect(() => {
    if (!hidden) invalidate();
  }, [hidden, invalidate]);
  useFrame(({ scene, camera }) => {
    if (hidden) return;
    const cur = pipeline.current;
    if (!cur) { gl.render(scene, camera); return; }
    if (progressRef.current && !cameraView && count > 0) {
      if (cur.dirty) {
        const previous = gl.getRenderTarget();
        try {
          const step = Math.max(1, Math.min(4, Math.ceil(count / 4)));
          const nextCount = Math.min(count, cur.capturedCount + step);
          updateVisibilityAtlas(gl, scene, layout, cur, cur.capturedCount, nextCount);
        } finally {
          gl.setRenderTarget(previous);
        }
        if (cur.dirty) {
          progressRef.current({ pct: Math.min(92, Math.round(14 + (cur.capturedCount / count) * 78)), label: `Đang tính vùng quan sát ${cur.capturedCount}/${count} camera…` });
          gl.render(scene, camera);
          invalidate();
          return;
        }
        progressRef.current({ pct: 96, label: 'Đang kết xuất khung hình vùng quan sát…' });
        applyTargetResolution(cur, 1600);
        cur.syncNeeded = true;
        cur.precompiled = false;
        renderCameraImage(gl, scene, camera as PerspectiveCamera, cur, layout, cameraView);
        cur.ready = true;
        lastCamPos.current.copy(camera.position);
        lastCamQuat.current.copy(camera.quaternion);
        movingFrames.current = 0;
        invalidate();
        return;
      }
      if (!cur.ready) {
        progressRef.current({ pct: 96, label: 'Đang kết xuất khung hình vùng quan sát…' });
        applyTargetResolution(cur, 1600);
        cur.syncNeeded = true;
        renderCameraImage(gl, scene, camera as PerspectiveCamera, cur, layout, cameraView);
        cur.ready = true;
        lastCamPos.current.copy(camera.position);
        lastCamQuat.current.copy(camera.quaternion);
        movingFrames.current = 0;
        invalidate();
        return;
      }
      progressRef.current(null);
    }
    if (!cameraView && count > 0) {
      const moved = Number.isNaN(lastCamPos.current.x)
        ? false
        : lastCamPos.current.distanceToSquared(camera.position) > 1e-5
          || Math.abs(lastCamQuat.current.dot(camera.quaternion)) < 0.999985;
      lastCamPos.current.copy(camera.position);
      lastCamQuat.current.copy(camera.quaternion);
      if (moved) {
        movingFrames.current++;
        if (movingFrames.current >= 2) {
          applyTargetResolution(cur, 960);
          if (settleTimer.current !== null) clearTimeout(settleTimer.current);
          settleTimer.current = globalThis.setTimeout(() => {
            settleTimer.current = null;
            movingFrames.current = 0;
            if (pipeline.current) {
              applyTargetResolution(pipeline.current, 1600);
              invalidate();
            }
          }, 140);
        }
      } else {
        movingFrames.current = 0;
        applyTargetResolution(cur, 1600);
      }
    }
    renderCameraImage(gl, scene, camera as PerspectiveCamera, cur, layout, cameraView, !cur.syncNeeded);
  }, 1);
  return null;
}
