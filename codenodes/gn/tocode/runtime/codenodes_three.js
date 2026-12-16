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
//   scene.add(cn.lod(THREE, terrain));                   // levels of detail, switched by distance
//   scene.add(cn.instanced(THREE, forest));              // instances drawn as InstancedMesh
//   const shapes = cn.colliders(terrain);                // collision shapes (see codenodes_game.js)
//   scene.add(cn.colliderHelper(THREE, shapes));         // ...and a wireframe to look at them
//   const big = cn.meshletMesh(THREE, terrain);          // meshlets: big.userData.cull(camera) each frame
//   cn.place(THREE, land, terrain);                      // where the object stood in Blender
//
// Blender is Z up and three.js is Y up, so everything here turns the geometry by default
// (yUp: false keeps Blender's axes).

import * as gn from "./codenodes_gn.js";
import * as game from "./codenodes_game.js";

// Put a three.js object where the exported object stood in Blender (module.matrix): its
// location, rotation and scale, turned Y-up. A module exported without an object leaves it be.
export function place(THREE, thing, module, options = {}) {
  if (!module || !module.matrix) return thing;
  const m = new THREE.Matrix4().fromArray(options.yUp === false ? module.matrix : game.turnMatrix(module.matrix));
  m.decompose(thing.position, thing.quaternion, thing.scale);
  return thing;
}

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
// value there and every material patched with it follows. options.colors: multiply the
// material's colour by the colour code nodes give each vertex.
export function patchMaterial(material, gpu, uniforms, options = {}) {
  const yUp = options.yUp !== false, colors = !!(options.colors && gpu.clock);
  material.onBeforeCompile = (shader) => {
    Object.assign(shader.uniforms, uniforms);
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\n' + gpu.vertex + (colors ? '\nout vec4 vCnColor;' : ''))
      .replace('#include <begin_vertex>',
        'vec3 cnP = cnDeform(position, normal, gl_VertexID);\n' + (colors ? 'vCnColor = cnColor;\n' : '') +
        (yUp ? 'vec3 transformed = vec3(cnP.x, cnP.z, -cnP.y);' : 'vec3 transformed = cnP;'));
    if (colors) {
      shader.fragmentShader = shader.fragmentShader
        .replace('#include <common>', '#include <common>\nin vec4 vCnColor;')
        .replace('#include <color_fragment>', '#include <color_fragment>\ndiffuseColor *= vCnColor;');
    }
  };
  material.customProgramCacheKey = () => 'codenodes:' + gpu.vertex.length + ':' + yUp + ':' + colors;
  material.needsUpdate = true;
  return material;
}

// The tree running on the graphics card. The mesh before it is moved is built once in
// JavaScript; the tree's vertex-moving part is the vertex shader; its sliders are uniforms.
// update(params) changes sliders. Only the ones in gpu.rebuilds build anything again.
// Lighting uses flat shading (normals from the surface itself), since the moved vertices
// never come back to JavaScript. A tree with code nodes moves with time: call
// setTime(seconds) each frame (or setTime(seconds, frame)); options.colors shows their colour.
// The geometry's bounds are the base mesh's, turned Y-up and grown by options.boundsMargin
// (metres; default a quarter of its size), since the shader moves the vertices after.
export function gpuMesh(THREE, module, params = {}, options = {}) {
  const gpu = module.gpu;
  if (!gpu) throw new Error(`CodeNodes: "${module.name}" has no GPU form; use mesh() instead`);
  const uniforms = {};
  const values = { ...params };
  const baseGeometry = (p) => {
    const g = gpu.base(p).mesh;
    const out = new THREE.BufferGeometry();
    out.setAttribute('position', new THREE.BufferAttribute(g.positions, 3));
    out.setAttribute('normal', new THREE.BufferAttribute(g.vertNormals(), 3));   // what code nodes see as v.normal
    const idx = [], fo = g.faceOffsets, cv = g.cornerVerts;
    for (let f = 0; f < g.nFaces; f++) for (let k = fo[f] + 2; k < fo[f + 1]; k++) idx.push(cv[fo[f]], cv[k - 1], cv[k]);
    out.setIndex(idx);
    // bounds as drawn: turned Y-up like the shader turns the vertices, and with room for how far
    // the shader moves them (options.boundsMargin, in metres; default a quarter of the size)
    out.computeBoundingBox();
    const b = out.boundingBox, yUp = options.yUp !== false;
    const box = yUp ? new THREE.Box3(new THREE.Vector3(b.min.x, b.min.z, -b.max.y), new THREE.Vector3(b.max.x, b.max.z, -b.min.y)) : b.clone();
    const size = box.getSize(new THREE.Vector3()).length();
    box.expandByScalar(options.boundsMargin ?? size * 0.25);
    out.boundingBox = box;
    out.boundingSphere = box.getBoundingSphere(new THREE.Sphere());
    return out;
  };
  const clock = {};
  const setUniforms = (p) => {
    const next = gpu.uniforms(p, clock);
    for (const key of Object.keys(next)) {
      if (uniforms[key]) {
        const v = next[key].value;
        if (uniforms[key].value && uniforms[key].value.set && Array.isArray(v)) uniforms[key].value.set(...v);
        else uniforms[key].value = next[key].type === 'bool' ? !!v : v;
      } else uniforms[key] = { value: UNIFORM(THREE, next[key]) };
    }
  };
  setUniforms(values);
  // one material for the whole surface: the tree's first, lit by face (the shader has no normals to give)
  let material = options.material;
  if (!material) {
    material = materials(THREE, module, (module.materials || []).slice(0, 1).map((m) => m.name), options)[0].clone();
    material.flatShading = true;
  }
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
  out.setTime = (seconds, frame) => {
    clock.time = seconds; clock.frame = frame;
    setUniforms(values);
    return out;
  };
  out.userData.uniforms = uniforms;
  return out;
}

// Run the GPU form and read the moved vertices back (WebGL2 transform feedback). For
// checking the shader against build(), or for colliders from exactly what is drawn.
// gl: a WebGL2 context, such as renderer.getContext(). Answers Blender-space positions.
// clock: { time, frame } for trees with code nodes (the export's time when left out).
export function evaluateOnGpu(gl, module, params = {}, clock = {}) {
  const gpu = module.gpu, base = gpu.base(params).mesh, uniforms = gpu.uniforms(params, clock);
  const compile = (type, source) => {
    const s = gl.createShader(type);
    gl.shaderSource(s, source); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error('CodeNodes shader: ' + gl.getShaderInfoLog(s));
    return s;
  };
  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER,
    `#version 300 es\nprecision highp float;\nprecision highp int;\nin vec3 position;\nin vec3 normal;\nout vec3 cnOut;\n${gpu.vertex}\n` +
    'void main() { cnOut = cnDeform(position, normal, gl_VertexID); gl_Position = vec4(0.0); }'));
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
  const normals = gl.createBuffer(), an = gl.getAttribLocation(program, 'normal');
  gl.bindBuffer(gl.ARRAY_BUFFER, normals);
  gl.bufferData(gl.ARRAY_BUFFER, base.vertNormals(), gl.STATIC_DRAW);
  if (an >= 0) { gl.enableVertexAttribArray(an); gl.vertexAttribPointer(an, 3, gl.FLOAT, false, 0, 0); }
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
  gl.deleteBuffer(input); gl.deleteBuffer(normals); gl.deleteBuffer(output); gl.deleteVertexArray(vao); gl.deleteTransformFeedback(tf); gl.deleteProgram(program);
  return out;
}

// ---- for games: levels of detail, instances, collision shapes, meshlets --------------------------

const built = (source, params) => gn.asGeometry(source && typeof source.build === 'function' ? source.build(params || {}) : source);
const shaded = (list, flat) => (flat ? list.map((m) => { const c = m.clone(); c.flatShading = true; return c; }) : list);

// A THREE.LOD: the geometry at several triangle budgets, switched by distance.
// options: { ratios: [1, 0.5, 0.25, 0.1], distances: [...], distanceScale }
export function lod(THREE, source, params = {}, options = {}) {
  const levels = game.lods(built(source, params), { yUp: options.yUp !== false, ratios: options.ratios, distanceScale: options.distanceScale });
  const out = new THREE.LOD();
  levels.forEach((level, i) => {
    const geometry = bufferGeometry(THREE, level);
    const m = new THREE.Mesh(geometry, shaded(materials(THREE, source, level.materials, options), level.flat));
    out.addLevel(m, options.distances ? options.distances[i] : level.distance);
  });
  out.userData.levels = levels.map((l) => ({ ratio: l.ratio, triangles: l.triangles, distance: l.distance }));
  return out;
}

// A group that draws a geometry's instances as THREE.InstancedMesh: one draw for every copy of
// each thing, instead of one big merged mesh. The geometry's own mesh comes along as a plain one.
export function instanced(THREE, source, params = {}, options = {}) {
  const geometry = built(source, params), yUp = options.yUp !== false, out = new THREE.Group();
  if (geometry.mesh && geometry.mesh.nFaces) out.add(mesh(THREE, { build: () => new gn.Geometry({ mesh: geometry.mesh }), materials: source.materials }, {}, options));
  const m4 = new THREE.Matrix4();
  for (const group of gn.instanceGroups(geometry)) {
    if (!group.geometry.mesh || !group.geometry.mesh.nFaces) continue;
    const g = bufferGeometry(THREE, group.geometry, {}, options), count = group.transforms.length / 16;
    const im = new THREE.InstancedMesh(g, materials(THREE, source, g.userData.materials, options), count);
    for (let i = 0; i < count; i++) {
      const m = Array.from(group.transforms.subarray(16 * i, 16 * i + 16));
      im.setMatrixAt(i, m4.fromArray(yUp ? game.turnMatrix(m) : m));
    }
    im.instanceMatrix.needsUpdate = true;
    im.computeBoundingSphere();
    out.add(im);
  }
  return out;
}

// Collision shapes for a module or geometry: see colliders() in codenodes_game.js for the levels.
export const colliders = (source, params = {}, options = {}) => game.colliders(built(source, params), options);

// Wireframes of collision shapes, to see what the physics will see.
export function colliderHelper(THREE, result, options = {}) {
  const out = new THREE.Group(), material = options.material || new THREE.LineBasicMaterial({ color: options.color || 0x33ff88 });
  const lines = (positions, indices) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.BufferAttribute(Float32Array.from(positions), 3));
    if (indices) g.setIndex(new THREE.BufferAttribute(Uint32Array.from(indices), 1));
    return g;
  };
  for (const shape of result.shapes) {
    let g;
    if (shape.type === 'box') {
      g = new THREE.EdgesGeometry(new THREE.BoxGeometry(shape.halfExtents[0] * 2, shape.halfExtents[1] * 2, shape.halfExtents[2] * 2));
      g.applyQuaternion(new THREE.Quaternion(...shape.quaternion)).translate(...shape.center);
    } else if (shape.type === 'hull') g = new THREE.EdgesGeometry(lines(shape.points, shape.indices), 1);
    else if (shape.type === 'trimesh') g = new THREE.WireframeGeometry(lines(shape.positions, shape.indices));
    else if (shape.type === 'heightfield') {
      const P = [], I = [], { rows, columns, heights, origin, cellSize } = shape;
      for (let r = 0; r < rows; r++) for (let c = 0; c < columns; c++) {
        P.push(origin[0] + c * cellSize[0], heights[r * columns + c], origin[1] + r * cellSize[1]);
        if (c + 1 < columns) I.push(r * columns + c, r * columns + c + 1);
        if (r + 1 < rows) I.push(r * columns + c, (r + 1) * columns + c);
      }
      g = lines(P, I);
    }
    if (!g) continue;
    for (const p of shape.placements) {
      const line = new THREE.LineSegments(g, material);
      line.position.set(...p.position); line.quaternion.set(...p.quaternion); line.scale.set(...p.scale);
      out.add(line);
    }
  }
  return out;
}

// A mesh cut into meshlets (small clusters with bounds). Call mesh.userData.cull(camera) before
// rendering: clusters that are off screen or facing away are left out of the draw.
// mesh.userData.stats says how many were drawn. options: { maxVertices, maxTriangles }
export function meshletMesh(THREE, source, params = {}, options = {}) {
  const level = game.lods(built(source, params), { yUp: options.yUp !== false, ratios: [1] })[0];
  const geometry = bufferGeometry(THREE, level), full = level.indices;
  // meshlets are made inside each material's run of triangles, so the runs stay whole
  const groups = (level.groups.length ? level.groups : [{ start: 0, count: full.length, material: 0 }]).map((group) => {
    const cut = game.meshlets({ positions: level.positions, indices: full.subarray(group.start, group.start + group.count) }, options);
    return { ...group, cut, shown: new Uint8Array(cut.count) };
  });
  const index = new Uint32Array(full.length), attribute = new THREE.BufferAttribute(index, 1);
  attribute.setUsage(THREE.DynamicDrawUsage);
  geometry.setIndex(attribute);
  const out = new THREE.Mesh(geometry, shaded(materials(THREE, source, level.materials, options), level.flat));
  const stats = { meshlets: groups.reduce((n, g) => n + g.cut.count, 0), drawn: 0, triangles: full.length / 3, drawnTriangles: 0 };
  const frustum = new THREE.Frustum(), matrix = new THREE.Matrix4(), eye = new THREE.Vector3();
  let last = '';
  const write = (masks) => {
    let at = 0;
    stats.drawn = 0;
    geometry.clearGroups();
    groups.forEach((group, k) => {
      const start = at, { cut } = group, mask = masks ? masks[k] : null;
      for (let m = 0; m < cut.count; m++) {
        if (mask && !mask[m]) continue;
        index.set(cut.indices.subarray(cut.ranges[2 * m], cut.ranges[2 * m] + cut.ranges[2 * m + 1]), at);
        at += cut.ranges[2 * m + 1]; stats.drawn++;
      }
      geometry.addGroup(start, at - start, group.material);
    });
    stats.drawnTriangles = at / 3;
    attribute.needsUpdate = true;
  };
  write(null);
  out.userData.stats = stats;
  out.userData.meshlets = groups.map((g) => g.cut);
  out.userData.cull = (camera) => {
    out.updateWorldMatrix(true, false);
    camera.updateMatrixWorld();
    // the camera's planes and position, seen from inside the mesh
    matrix.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse).multiply(out.matrixWorld);
    frustum.setFromProjectionMatrix(matrix);
    out.worldToLocal(eye.setFromMatrixPosition(camera.matrixWorld));
    const view = { position: [eye.x, eye.y, eye.z], planes: frustum.planes.map((p) => [p.normal.x, p.normal.y, p.normal.z, p.constant]) };
    let key = '';
    for (const group of groups) { game.visibleMeshlets(group.cut, view, group.shown); key += String.fromCharCode(...group.shown) + '|'; }
    if (key !== last) { last = key; write(groups.map((g) => g.shown)); }
    return stats;
  };
  out.frustumCulled = false;
  return out;
}

export { game };
