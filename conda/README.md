# conda-forge recipe

`recipe.yaml`, `build.sh` and `run_test.sh` here are the working copy of the
recipe to submit to
[staged-recipes](https://github.com/conda-forge/staged-recipes) (as
`recipes/debasher/` there): conda-forge does not read recipes from this
repository. Once the recipe is accepted, conda-forge keeps it in a
repository of its own, `conda-forge/debasher-feedstock`, and a change made
there has to be brought back here. The package installs the engine, the
Python SDK, the FastAPI backend and the web UI (`debasher_webui`).

The recipe is in the v1 format (`recipe.yaml`, built with `rattler-build`),
which conda-forge asks of new recipes.

## The source tarball

The source is the tarball of a plain `make dist`. It ships the generated
`configure` script and `Makefile.in` files, so the build needs neither
autoconf nor automake. It carries no built frontend, since conda-forge asks
for everything compiled to be built from its sources: the build runs `npm ci`
and `npm run build`, for which it needs the network and the `nodejs` of its
requirements.

The frontend bundles npm packages, whose licenses have to go in the package:
the build of the frontend writes them, and `license_file` names the files.

## Tool paths and the noarch package

`configure` writes the absolute path of each tool it finds (`bash` in the
shebang, `sed`, `flock`, `dot`, ...) into the scripts it builds. For a
single `noarch: generic` package that runs on Linux and on macOS, each of
those paths has to point inside the environment where the package is
installed:

- The tools the engine needs (Bash 4.3 or newer, the GNU coreutils,
  findutils, sed, grep and gawk, diffutils, gzip, `flock` from util-linux,
  Graphviz) are `host` requirements, not only `run` ones, so `configure`
  finds them under `$PREFIX`, which conda rewrites on install. Otherwise it
  would take the build machine's own, which on macOS would be Bash 3.2 and
  BSD tools, or a path that does not exist at all.
- The optional tools (`Rscript`, `perl`, `groovy`, `java`, `docker`, `ssh`,
  `wget`, `pandoc`, and the `bats` and `pytest` that `debasher_test` runs)
  are not requirements of the package. `build.sh` presets their autoconf
  cache variables to bare names, so they are looked up in the `PATH` at run
  time, as the Slurm commands are.
- `conda` is the one of `CONDA_EXE` at run time, which conda sets in every
  shell where it is initialized. `build.sh` keeps `configure` from writing
  the one of the build machine.
- Node.js builds the frontend and the MCP server, and only
  `debasher_mcp` needs it at run time: it takes the `node` in the `PATH`.

Python is a host requirement for the same reason, and the engine's Python
modules go to `lib/debasher/python/`, a directory that does not depend on
the version of Python, so the package runs with any Python 3.

`run_test.sh` checks that no installed script holds a path outside the
environment, runs a few example programs to their end, and starts the web
UI's server and loads a program through its API.

## Cutting a release for this recipe

1. From a clean checkout, at the commit or tag of the release:
   ```bash
   ./reconf && ./configure --disable-frontend && make dist
   ```
2. Upload the resulting `debasher-<version>.tar.gz` as an asset of the GitHub
   release `v<version>` (the URL that `recipe.yaml` expects).
3. Put the output of `sha256sum debasher-<version>.tar.gz` into the `sha256`
   of `recipe.yaml`, and the version into its `version`.
4. Reset the build `number` to 0 if this is a new version, or increase it for
   a rebuild of the same one.

## HPC (Slurm) support

`configure.ac` bakes the Slurm tool names (`SBATCH`, `SRUN`, ...) in as
bare command names rather than absolute paths, and
`engine/debasher_lib_sched.sh` / `debasher_lib_sched_slurm.sh` resolve them
via `command -v` at run time rather than trusting what `configure` saw on
the build machine. So this package works correctly whether or not Slurm
was present when conda-forge built it: a `conda install`ed copy on an HPC
login node with Slurm on `PATH` uses it, and one on a laptop without Slurm
falls back to the builtin scheduler, exactly as a from-source build would.

## Testing locally

The release asset that `recipe.yaml` names does not exist before the release,
so `make_local_recipe.sh` writes a copy of the recipe whose source is a local
tarball, with its sha256:

```bash
conda create -n rattler -c conda-forge rattler-build
conda activate rattler
conda/make_local_recipe.sh debasher-<version>.tar.gz /tmp/recipe
rattler-build build --recipe /tmp/recipe/recipe.yaml \
    --output-dir /tmp/rbuild -c conda-forge
```

This also runs the recipe's test. The package is noarch, so the one built on
Linux is the one that macOS users install. To check it on a Mac, or with
another Python, install it into a new environment and run `run_test.sh`
there, with `PREFIX` set to the environment:

```bash
conda create -n debasher-test -c file:///tmp/rbuild -c conda-forge \
    debasher curl python=3.11
conda activate debasher-test
PREFIX="$CONDA_PREFIX" bash conda/run_test.sh
```

The workflow `.github/workflows/conda.yml` does all of this on every push: it
builds the tarball and the package on Linux, running the recipe's test, and
then installs the package on macOS, on Apple silicon and on Intel, with
Python 3.11, and runs `run_test.sh` there, without Homebrew's GNU tools in the
`PATH`, so that the package has to bring its own.
