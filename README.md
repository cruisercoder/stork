<meta property="og:title" content="Stork">
<meta property="og:description" content="A minimal source package installer in zero depedency python">
<meta property="og:image" content="https://cruisercoder.github.io/stork/stork.png">
<meta property="og:type" content="website">

# stork

<img src="stork.png" alt="stork logo" width="100" height="100" />

A minimal source package installer in zero depedency python.

This is intended to help with building and installing source code
libraries when custom configuration, control, visibility, and 
placement is needed.  This use case is between one-off scripts 
for each library and a fully fleged package manangement system. 
This script allows for rapid experimentation with new libraries
by caching results at each stage of the installation.

Example:

Package definitions are stored at the root of the repo tree (stork.toml):

```toml
[fmt]
version = "12.2.1"
profile = "library"
download_url = "https://github.com/fmtlib/fmt/archive/$version.tar.gz"
build_type = "cmake"
static = true
```

This command, when executed in the root of the repo, will
download, unpack, build, and install the library in the
lib directory by default:

```sh
stork fmt
```

Package artifacts, such as the download, build directory, and other artifacts
are stored in $HOME/.cache/stork. The stamp files that mark completion
of each stage (clearable with --reset, --rebuild, and --reinstall) are also
stored there.


## general notes

The build artifacts are kept external to the develoment workspace in
~/.cache/stork. This prevent redundant downloads in either the source tree
or in the build directories. Within the third_party_lib directory, there is a
download directory, a build directory and a log directory. 

There are two types of installs. command installs are installed in ~/.local
into a single unified install directory.  Library installs are installed in the
root of the source tree in a 'lib' directory seperated out by package. The lib
directory is not intended to be under version control. 

For the build and download directories, artifacts are kept in sub-directories
by name and version.

You can reset a build step by deleting a directory, however, the prefered way is through
CLI arguments (such as --reset).  The installer uses stamp files to keep track
of completed steps and these stamp files are contained within these directories
in a .stamp subdirectory.

Misc Notes:

- stork.py currently does not require additional dependencies (python or otherwise)
- file based configration typically comes from a file called stork.toml in cwd
- logs of the install are stored in ~/.third_party_lib/log (if enabled)

## install with pip

install with pip
```sh
python3 -m pip install --user .
```

install with pip and link to development version for live editing
```sh
python3 -m pip install --user -e .
```

## install with uv

uv system install 
```sh
uv pip install --system . 
```

uv system install with link to deelopment version
```sh
uv pip install --system -e .
```

## command line example 

```sh
stork # install everything
stork fmt ada # install just fmt and ada
stork fmt --reinstall # force reinstall steps of fmt
stork fmt --rebuild # force rebuild steps of fmt
stork fmt --reset # force reset of all steps
```

## config example

```toml
[fmt]
version = "12.1.0"
profile = "library"
download_url = "https://github.com/fmtlib/fmt/archive/$version.tar.gz"
build_type = "cmake"
static = true
```

## install configuration guide

| Name | Description |
| ------ | ----- |
| name | The name of the package |
| version | The version of the package |
| profile | The profile name. Profiles are sets of defaults for configuration |
| enable | enabler/disabler for install.  Default: true |
| download_type | The download type (http, clone) |
| download_url | The download url. Can be string or array or urls. Variables: $version |
| build_type | The build type (make, cmake, command) | 
| build_command | The command use for a 'command' build_tupe |
| build_subdir | The subdirectory of the package to build in if needed |
| build_env | A object (dictionary) of environment varables to set for configure. Variables: $PACKAGE_dir.|
| install_type | The install type (make, cmake, copy, source_copy, command). Defaults to the build type. |
| install_copy_pattern | A regex pattern for the 'copy' install type |
| install_copy_map_source | (true/false). ensure that source files are copied under directores like include and src|
| install_command | The command use for a 'command' install_type. Variables: $install_dir |
| install_root_type | seperate (seperated directories), unfied (all installs overlaid). The unfied type does not clear the install diretory. |
| install_root_dir | The root directory for installs. Variables: $home, $workspace |
| build_options | Options as a dictionary to pass to the build. Use a value of false to indicate flags. |
| cmake_build_options | Options as a dictionary to pass to cmake.  Options are automaically prefixed for cmake with -D. Use deps for include and lib dependencies rather than setting directly.|
| build_args | an array of command arguments (flags, flags with =, etc) to send to the build command.|
| deps | An array of the names of other packages that are dependencies. This will setup include and lib paths for the dependencies. |

## Build arguments

(obselete)
For the build argument settings (build_options, cmake_build_options,
build_args, etc), you can specify the install directory of another library as a
variable within the string  as $<library>_dir. Example: $curl_dir would be the
path for the curl install directory.

## profile defaults

The library profile:

| Name | Value |
| ------ | ----- |
| download_type | http |
| install_root_type | separate |
| install_root_dir | $workspace/lib |

The tool profile:

| Name | Value |
| ------ | ----- |
| download_type | http |
| install_root_type | unified |
| install_root_dir | $home/.local |

# Notes

- the install_type of copy will copy from the download directory if there is no build_type


