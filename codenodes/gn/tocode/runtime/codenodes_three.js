// CodeNodes: Nodes to Code for three.js. Nothing is imported: hand THREE in, so this works
// with whichever three.js build your page already loads.
//
//   import * as THREE from "three";
//   import * as cn from "./codenodes_three.js";
//   import terrain from "./terrain.js";                  // written by Nodes to Code
//
//   scene.add(cn.mesh(THREE, terrain, { Height: 6 }));   // real geometry, built in JavaScript
//
//   const land = cn.gpuMesh(THREE, terrain);             // or: the tree as a vertex shader
//   scene.add(land);
//   land.update({ Height: 6 });                          // sliders are uniforms: nothing rebuilds
//
// Blender is Z up and three.js is Y up, so everything here turns the geometry by default
// (yUp: false keeps Blender's axes).

import * as gn from "./codenodes_gn.js";

const tris = (source, params, options) => {
  const geometry = source && typeof source.build === 'function' ? source.build(params || {}) : source;
  return gn.toTriangles(geometry, { yUp: options.yUp !== false, instances: options.instances });
};

// A geometry (or a module's build) as a THREE.BufferGeometry, one group for each material.
export function bufferGeometry(THREE, source, params = {}, options = {}) {
  const t = source && source.positions && source.indices && !source.mesh ? source : tris(source, params, options);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(t.positions, 3));
  if (t.normals && t.normals.length) g.setAttribute('normal', new THREE.BufferAttribute(t.normals, 3));
  if (t.uvs) g.setAttribute('uv', new THREE.BufferAttribute(t.uvs, 2));
  g.setIndex(new THREE.BufferAttribute(t.indices, 1));
  for (const group of t.groups || []) g.addGroup(group.start, group.count, group.material);
  g.userData.materials = t.materials || [];
  g.computeBoundingSphere();
  g.computeBoundingBox();
  return g;
}

// three.js materials standing in for the Blender ones: colour, roughness and metal.
export function materials(THREE, module, names, options = {}) {
  const known = new Map((module && module.materials || []).map((m) => [m.name, m]));
  const make = (name) => {
    if (options.materials && options.materials[name]) return options.materials[name];
    const m = known.get(name) || { color: [0.8, 0.8, 0.8], roughness: 0.5, metalness: 0 };
    const out = new THREE.MeshStandardMaterial({ roughness: m.roughness, metalness: m.metalness, name: name || 'default' });
    out.color.setRGB(m.color[0], m.color[1], m.color[2]);     // Blender's colours are linear
    if (m.emissive) out.emissive.setRGB(m.emissive[0], m.emissive[1], m.emissive[2]);
    return out;
  };
  return names.length ? names.map(make) : [make(null)];
}

// A module built into a THREE.Mesh with its materials. mesh.userData.rebuild(params) builds again.
export function mesh(THREE, module, params = {}, options = {}) {
  const geometry = bufferGeometry(THREE, module, params, options);
  const out = new THREE.Mesh(geometry, materials(THREE, module, geometry.userData.materials, options));
  out.userData.rebuild = (next = {}) => {
    const fresh = bufferGeometry(THREE, module, next, options);
    out.geometry.dispose();
    out.geometry = fresh;
    return out;
  };
  return out;
}

// ---- the GPU form ---------------------------------------------------------------------------

const UNIFORM = (THREE, u) => (u.type === 'vec3' ? new THREE.Vector3(...u.value) :
  u.type === 'vec4' ? new THREE.Vector4(...u.value) : u.type === 'bool' ? !!u.value : u.value);

// Make any three.js material run a tree's vertex shader. `uniforms` is shared: change a
// value there and every material patched with it follows.
export function patchMaterial(material, gpu, uniforms, options = {}) {
  const yUp = options.yUp !== false;
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\n' + gpu.vertex)
      .replace('#include <begin_vertex>',
        'vec3 cnP = cnDeform(position, gl_VertexID);\n' +
        (yUp ? 'vec3 transformed = vec3(cnP.x, cnP.z, -cnP.y);' : 'vec3 transformed = cnP;'));
  };
  material.customProgramCacheKey = () => 'codenodes:' + gpu.vertex.length + ':' + yUp;
  material.needsUpdate = true;
  return material;
}

// The tree running on the graphics card. The mesh before it is moved is built once in
// JavaScript; the tree's vertex-moving part is the vertex shader; its sliders are uniforms.
// update(params) changes sliders. Only the ones in gpu.rebuilds build anything again.
// Lighting uses flat shading (normals from the surface itself), since the moved vertices
// never come back to JavaScript.
export function gpuMesh(THREE, module, params = {}, options = {}) {
  const gpu = module.gpu;
  if (!gpu) throw new Error(`CodeNodes: "${module.name}" has no GPU form; use mesh() instead`);
  const uniforms = {};
  const values = { ...params };
  const baseGeometry = (p) => {
    const g = gpu.base(p).mesh;
    const out = new THREE.BufferGeometry();
    out.setAttribute('position', new THREE.BufferAttribute(g.positions, 3));
    const idx = [], fo = g.faceOffsets, cv = g.cornerVerts;
    for (let f = 0; f < g.nFaces; f++) for (let k = fo[f] + 2; k < fo[f + 1]; k++) idx.push(cv[fo[f]], cv[k - 1], cv[k]);
    out.setIndex(idx);
    return out;
  };
  const setUniforms = (p) => {
    const next = gpu.uniforms(p);
    for (const key of Object.keys(next)) {
      if (uniforms[key]) {
        const v = next[key].value;
        if (uniforms[key].value && uniforms[key].value.set && Array.isArray(v)) uniforms[key].value.set(...v);
        else uniforms[key].value = next[key].type === 'bool' ? !!v : v;
      } else uniforms[key] = { value: UNIFORM(THREE, next[key]) };
    }
  };
  setUniforms(values);
  const material = options.material || new THREE.MeshStandardMaterial({ color: 0x9aa58c, roughness: 0.9, flatShading: true });
  patchMaterial(material, gpu, uniforms, options);
  const out = new THREE.Mesh(baseGeometry(values), material);
  out.frustumCulled = false;                 // the shader moves vertices outside the base's bounds
  // shadows need the same vertex shader in the depth pass
  out.customDepthMaterial = patchMaterial(new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking }), gpu, uniforms, options);
  out.customDistanceMaterial = patchMaterial(new THREE.MeshDistanceMaterial(), gpu, uniforms, options);
  const key = (p) => JSON.stringify(gpu.rebuilds.map((name) => p[name]));
  let built = key(values);
  out.update = (changes = {}) => {
    Object.assign(values, changes);
    const now = key(values);
    if (now !== built) { out.geometry.dispose(); out.geometry = baseGeometry(values); built = now; }
    setUniforms(values);
    return out;
  };
  out.userData.uniforms = uniforms;
  return out;
}

// Run the GPU form and read the moved vertices back (WebGL2 transform feedback). For
// checking the shader against build(), or for colliders from exactly what is drawn.
// gl: a WebGL2 context, such as renderer.getContext(). Answers Blender-space positions.
export function evaluateOnGpu(gl, module, params = {}) {
  const gpu = module.gpu, base = gpu.base(params).mesh, uniforms = gpu.uniforms(params);
  const compile = (type, source) => {
    const s = gl.createShader(type);
    gl.shaderSource(s, source); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error('CodeNodes shader: ' + gl.getShaderInfoLog(s));
    return s;
  };
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER,
    `#version 300 es\nprecision highp float;\nprecision highp int;\nin vec3 position;\nout vec3 cnOut;\n${gpu.vertex}\n` +
    'void main() { cnOut = cnDeform(position, gl_VertexID); gl_Position = vec4(0.0); }'));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, '#version 300 es\nprecision highp float;\nout vec4 c;\nvoid main() { c = vec4(0.0); }'));
  gl.transformFeedbackVaryings(program, ['cnOut'], gl.SEPARATE_ATTRIBS);
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error('CodeNodes shader: ' + gl.getProgramInfoLog(program));
  gl.useProgram(program);
  for (const [name, u] of Object.entries(uniforms)) {
    const loc = gl.getUniformLocation(program, name);
    if (loc === null) continue;
    if (u.type === 'float') gl.uniform1f(loc, u.value);
    else if (u.type === 'int') gl.uniform1i(loc, u.value);
    else if (u.type === 'bool') gl.uniform1i(loc, u.value ? 1 : 0);
    else if (u.type === 'vec3') gl.uniform3fv(loc, u.value);
    else if (u.type === 'vec4') gl.uniform4fv(loc, u.value);
  }
  const vao = gl.createVertexArray(), input = gl.createBuffer(), output = gl.createBuffer();
  gl.bindVertexArray(vao);
  gl.bindBuffer(gl.ARRAY_BUFFER, input);
  gl.bufferData(gl.ARRAY_BUFFER, base.positions, gl.STATIC_DRAW);
  const at = gl.getAttribLocation(program, 'position');
  gl.enableVertexAttribArray(at);
  gl.vertexAttribPointer(at, 3, gl.FLOAT, false, 0, 0);
  gl.bindBuffer(gl.ARRAY_BUFFER, output);
  gl.bufferData(gl.ARRAY_BUFFER, base.positions.byteLength, gl.STATIC_READ);
  gl.bindBuffer(gl.ARRAY_BUFFER, null);
  const tf = gl.createTransformFeedback();
  gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, tf);
  gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER, 0, output);
  gl.enable(gl.RASTERIZER_DISCARD);
  gl.beginTransformFeedback(gl.POINTS);
  gl.drawArrays(gl.POINTS, 0, base.nVerts);
  gl.endTransformFeedback();
  gl.disable(gl.RASTERIZER_DISCARD);
  gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK, null);
  const out = new Float32Array(base.positions.length);
  gl.bindBuffer(gl.ARRAY_BUFFER, output);
  gl.getBufferSubData(gl.ARRAY_BUFFER, 0, out);
  gl.bindBuffer(gl.ARRAY_BUFFER, null);
  gl.bindVertexArray(null);
  gl.deleteBuffer(input); gl.deleteBuffer(output); gl.deleteVertexArray(vao); gl.deleteTransformFeedback(tf); gl.deleteProgram(program);
  return out;
}
