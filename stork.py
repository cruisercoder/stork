#!/usr/bin/env python3

import os
import platform
import re
import sys
import shutil
import subprocess
import tomllib
import argparse
from pathlib import Path
from string import Template

stages = [
    'download',
    'unpack',
    'build_pre',
    'configure',
    'build',
    'install']

profiles = {
    'library': {
        'download_type': 'http',
        "install_root_type": "separate",
        "install_root_dir": "$workspace/lib",
     },
     'tool': {
        'download_type': 'http',
        "install_root_type": "unified",
        "install_root_dir": "$home/.local",
     },
}

def main():

    parser = argparse.ArgumentParser(
        prog='stork',
        description='minimal python package installer')

    parser.add_argument(
        "-c", "--config",
        type=Path,
        default="stork.toml",
        help="Path to configuration file (default: %(default)s)")
    parser.add_argument('-o','--out', help='set output directory')
    parser.add_argument('-s','--show', action='store_true', help='show command output instead of file log')
    parser.add_argument('--reinstall', action='store_true', help='reinstall package')
    parser.add_argument('--rebuild', action='store_true', help='rebuild package')
    parser.add_argument('--reset', action='store_true', help='reset all install steps for a package')
    parser.add_argument('--enable', action='store_true', help='enable package (overiding config file)')
    parser.add_argument('names', nargs='*', help='package names to install')
    args = parser.parse_args()

    # get the workspace dir early before it changes

    context = {
        'config': args.config,
        'names': args.names,
        'out': args.out,
        'show': args.show,
        'reinstall': args.reinstall,
        'rebuild': args.rebuild,
        'reset': args.reset,
        'enable': args.enable,
        'workspace_dir': get_workspace_dir(),
        'program_dir': get_program_dir()
    }

    config_path = args.config
    print("using config file {}\n".format(config_path))
    with open(config_path, 'rb') as f:
        packages = tomllib.load(f)

    stork(packages, context)


def stork(packages, context):
    workspace_dir = get_workspace_dir()

    names = context['names']
    if names:
        stork_list(packages, context, names)
        return

    # otherwise install all
    for name, config in packages.items():
        stork_single(name, packages, config, context, profiles)

def stork_list(packages, context, names):
        for name in names:
            if not name in packages:
                raise Exception("name {} not a package, packages: {}"
                    .format(name, ", ".join(list(packages))))
            stork_single(name, packages, packages[name], context, profiles)

def stork_single(name, packages, config, context, profiles):

    workspace_dir = context['workspace_dir']
    enable = get_config_default(config, 'enable' ,True) or context['enable']

    if not enable:
        print("package {} disabled, skipping".format(name))
        return

    conf = {}

    profile = get_config_default(config, 'profile', None)
    if profile:
        prof = profiles[profile]
        conf.update(prof)
    
    conf.update(config)
    
    home = os.environ['HOME']

    version = get_config_default(conf, 'version', 'latest')
    download_type = get_config_default(conf, 'download_type', 'http')

    download_url = get_download_url_list(config)

    build_type = get_config_default(conf, 'build_type')
    mode = 'release'
    tpl_root_dir = "{}/.cache/stork".format(home)
    stamp_root_dir = "{}/{}".format(tpl_root_dir,"stamp")
    stamp_dir = "{}/{}/{}".format(stamp_root_dir, name, version)
    download_root_dir = "{}/{}".format(tpl_root_dir,"download")
    download_dir = "{}/{}/{}".format(download_root_dir, name, version)
    build_root_dir = "{}/{}".format(tpl_root_dir,"build")
    build_dir = "{}/{}/{}/{}".format(build_root_dir, name, version, mode)
    install_root_type = conf['install_root_type']

    if context['out']:
        install_root_dir = (Path(workspace_dir) / context['out']).resolve()
        print(install_root_dir)
    else:
        install_root_dir = Template(conf['install_root_dir']).safe_substitute(home = home, workspace = workspace_dir);

    unpack_type = None
    if is_archive(download_url):
        unpack_type = "archive"
    elif download_type == "clone":
        unpack_type = "clone"

    if install_root_type == "separate":
        install_dir = "{}/{}/{}/{}".format(install_root_dir, name, version, mode)
    elif install_root_type == "unified":
        install_dir = install_root_dir
    else:
        raise Exception("unknown install_root_type: {}".format(install_root_type));

    ctx = {
        'name': name,
        'workspace_dir': workspace_dir,
        'config': conf,
        'packages': packages,
        'reset': context['reset'],
        'reinstall': context['reinstall'] or context['rebuild'] or context['reset'],
        'rebuild': context['rebuild'] or context['reset'],
        'enable_log': get_config_default(conf, 'enable_log', not context['show']),
        'version': version,
        'download_type': download_type,
        'download_url': get_download_url_list(config),
        'commit_hash': get_config_default(conf, 'commit_hash'),
        'unpack_type': unpack_type,
        'build_type': build_type,
        'install_type': get_config_default(conf, 'install_type', build_type),
        'build_pre_command': get_config_default(conf, 'build_pre_command'),
        'build_command': get_config_default(conf, 'build_command'),
        'build_subdir': get_config_default(conf, 'build_subdir'),
        'install_command': get_config_default(conf, 'install_command'),
        'download_root_dir': download_root_dir,
        'build_root_dir': build_root_dir,
        'install_root_type': install_root_type,
        'install_root_dir': install_root_dir,
        'tpl_root_dir': tpl_root_dir,
        'build_options': get_config_default(conf, 'build_options', {}),
        'cmake_build_options': get_config_default(conf, 'cmake_build_options', {}),
        'build_args': get_config_default(conf, 'build_args', []),
        'build_env': get_config_default(conf, 'build_env', {}),
        'mode': 'release',
        'download_dir': download_dir,
        'stamp_dir': stamp_dir,
        'build_dir': build_dir,
        'install_dir': install_dir,
        'install_copy_pattern': get_list_config_default(conf, 'install_copy_pattern'),
        'install_copy_map_source': get_config_default(conf, 'install_copy_map_source', None),
        'static': get_config_default(conf,'static', False),
        'deps': get_config_default(conf, 'deps', []),
        'log_file': None,
    }

    resolve_stamps(ctx)

    ctx['build_args_resolver'] = Resolver(ctx, args_resolver)
    ctx['build_env_resolver'] = Resolver(ctx, env_resolver)

    enable_log = ctx['enable_log']
    log_dir = ctx['log_dir'] = "{}/log".format(tpl_root_dir)
    log_path = ctx['log_path'] = "{}/{}.log".format(log_dir, name)

    logfile = ctx['logfile'] = log_open(log_path)
    logfile.write(f"logging to file: {enable_log}\n")
    #log_file.close()


    do_package(ctx)


def do_package(ctx):
    name = ctx['name']
    build_dir = ctx['build_dir']
    build_subdir = ctx['build_subdir']
    download_dir = ctx['download_dir']
    install_dir = ctx['install_dir']
    log_path = ctx['log_path']
    install_type = ctx['install_type']
    install_root_type = ctx['install_root_type']
    build_pre_command = ctx['build_pre_command']

    if check_stamp(ctx, "download"):
        do_download(ctx)
        stamp(ctx,'download')

    if check_stamp(ctx, "unpack"):
        do_unpack(ctx)
        stamp(ctx,'unpack')

    if build_pre_command and check_stamp(ctx, "build_pre"):
        do_build_pre(ctx)
        stamp(ctx,'build_pre')

    if check_stamp(ctx, "build"):
        do_build(ctx)
        stamp(ctx,'build')

    if check_stamp(ctx, "install"):
        do_install(ctx)
        stamp(ctx,'install')

    print(f"\nSUMMARY for {name}\n")
    print("download dir:   {}".format(download_dir))
    print("build dir:      {}".format(build_dir))
    print("install dir:    {}".format(install_dir))
    print("log file:       {}".format(log_path))
    print("\n")

def do_download(ctx):
    name = ctx['name']
    download_type = ctx['download_type']
    download_dir = ctx['download_dir']

    remkdirs(download_dir)
    chdir(download_dir)
    download_dispatch[download_type](ctx)

def do_unpack(ctx):
    name = ctx['name']
    download_dir = ctx['download_dir']
    build_dir = ctx['build_dir']
    unpack_type = ctx['unpack_type']

    remkdirs(build_dir)

    if unpack_type:
        unpack_dispatch[unpack_type](ctx)

def do_configure(ctx):
    name = ctx['name']
    resolver = ctx['build_args_resolver']
    abs_install_dir = os.path.abspath(ctx['install_dir'])
    build_options = ctx['build_options']

    args = []
    args.extend(ctx['build_args'])
    
    if isinstance(build_options, dict):
        flags = {}
        flags.update(build_options)
        args.extend(["{}={}".format(k,v) if v else k for (k,v) in flags.items()]);
    elif isinstance(build_options, list):
        args.extend(build_options)

    env = ctx['build_env'] 
    renv = {k:resolver(v) for (k,v) in env.items()}

    #run_env(ctx, renv, './configure',"--prefix={}".format(abs_install_dir), args)

    # TODO, fix
    l = ['./configure',"--prefix={}".format(abs_install_dir)]
    if args:
       l.extend(args)

    # TODO: fix
    if ctx['name'] == "curl" and platform.system() == "Darwin":
        l.append("--with-secure-transport")
    else:
        l.append("--with-openssl")

    cmd = " ".join(l)
    run_shell(ctx, cmd)


def do_build(ctx):
    name = ctx['name']
    build_dir = ctx['build_dir']
    build_subdir = ctx['build_subdir']
    build_type = ctx['build_type']

    if build_type:
        chdir(build_dir)
        chdir(get_package_dir("."))
        if build_type in build_dispatch:
            if build_subdir:
               chdir(build_subdir)
            build_dispatch[ctx['build_type']](ctx)
    else:
        print("no build step")
       

def do_install(ctx):
    name = ctx['name']
    build_dir = ctx['build_dir']
    build_subdir = ctx['build_subdir']
    install_dir = ctx['install_dir']
    install_type = ctx['install_type']
    install_root_type = ctx['install_root_type']

    # ensure install_dir directory exists
    if install_root_type == "separate":
        remkdirs(install_dir)
    else:
        mkdirs(install_dir)

    if install_type:
        chdir(get_install_source_dir(ctx))
        if build_subdir:
            chdir(build_subdir)
        install_dispatch[install_type](ctx)
    else:
        print("no install step")


def download_http(ctx):
    for url in ctx['download_url']:
        fetch(ctx, url)

def download_clone(ctx):
    for url in ctx['download_url']:
        run(ctx, 'git', 'clone', url)

def unpack_archive(ctx):
    unpack(ctx, ctx['download_dir'], ctx['build_dir'])

def unpack_clone(ctx):
    # for clone, just create a simlink in the build directory to the clone dir
    name = ctx['name']
    download_dir = ctx['download_dir']
    build_dir = ctx['build_dir']
    source_dir = get_package_dir(download_dir)
    commit_hash = ctx['commit_hash']
    symlink(source_dir, "{}/{}".format(build_dir,name))

    if commit_hash: 
        chdir(source_dir)
        run(ctx, 'git', 'checkout', commit_hash)

def do_build_pre(ctx):
    build_dir = ctx['build_dir']
    build_pre_command = ctx['build_pre_command']
    chdir(build_dir)
    chdir(get_package_dir("."))
    run_shell(ctx,build_pre_command)

def build_make(ctx):
    make_build(ctx)

def build_cmake(ctx):
    top = os.getcwd()

    #chdir("build-static")
    #cmake_build(ctx, False)

    chdir(top)
    chdir("build")
    cmake_build(ctx)

def build_pre_command(ctx):
    cmd = ctx['build_pre_command']
    run_shell(ctx,cmd)

def build_command(ctx):
    #run_shell(ctx, ctx['build_command'])
    build_command = ctx['build_command']
    install_dir = ctx['install_dir']
    cores = os.cpu_count()
    cmd = Template(build_command).safe_substitute(install_dir = install_dir, cores = cores)
    run_shell(ctx,cmd)

def install_make(ctx):
    run(ctx, 'make','install')

def install_cmake(ctx):
    chdir('build')
    run(ctx, 'ninja','install')

def install_copy(ctx):
    install_dir = ctx['install_dir']
    pattern = ctx['install_copy_pattern']
    install_copy_map_source = ctx['install_copy_map_source']
    source_dir = get_install_source_dir(ctx)

    if install_copy_map_source:
        path_map = source_path_map;
    else:
        path_map = None

    if pattern:
        pl = [re.compile(p) for p in pattern]
        filt = lambda s: pattern_list_match(pl,s)
    else:
        filt = None

    CopyTree(filt=filt, path_map=path_map).copy(source_dir, install_dir)


#### dispatch functions


def make_build(ctx):
    name = ctx['name']
    build_dir = ctx['build_dir']
    cores = os.cpu_count()

    if check_stamp(ctx, "configure"):
        do_configure(ctx)
        stamp(ctx, 'configure')

    run(ctx, 'make',"-j{}".format(cores))

def cmake_build(ctx):
    static = ctx['static']
    resolver = ctx['build_args_resolver']
    options = ctx['build_options']
    cmake_options = ctx['cmake_build_options']
    deps = ctx['deps']

    flags = {
        'CMAKE_INSTALL_PREFIX' : ctx['install_dir'],
        'CMAKE_BUILD_TYPE': 'Release',
    }

    # TODO: add to any existing from options
    include_path = []
    library_path = []
    if deps:
        for name in deps:
            install_dir = get_install_dir(ctx, name)
            include_path.append("{}/include".format(install_dir))
            library_path.append("{}/lib".format(install_dir))

        flags["CMAKE_INCLUDE_PATH"] = ';'.join(include_path)
        flags["CMAKE_LIBRARY_PATH"] = ';'.join(library_path)

    if not static:
       flags['BUILD_SHARED_LIBS'] = 'TRUE'
       flags['CMAKE_POSITION_INDEPENDENT_CODE'] = 'TRUE'

    args = []
    args.extend(ctx['build_args'])

    flags.update(cmake_options)
    flags.update(options)
    args.extend(["-D{}={}".format(k,v) for (k,v) in flags.items()])

    rargs = [resolver(a) for a in args]

    run(ctx, 'cmake', '-G Ninja', rargs, '..')
    run(ctx, 'ninja')


def install_command(ctx):
    install_dir = ctx['install_dir']
    install_command = ctx['install_command']
    cmd = Template(install_command).safe_substitute(install_dir = install_dir)
    run_shell(ctx,cmd)

#### dispatch dictionary setup

download_dispatch = {
    'http': download_http,
    'clone': download_clone,
}

unpack_dispatch = {
    'archive': unpack_archive,
    'clone': unpack_clone,
}

build_dispatch = {
    'make': build_make,
    'cmake': build_cmake,
    'command': build_command,
}

install_dispatch = {
    'make': install_make,
    'cmake': install_cmake,
    'copy': install_copy,
    'command': install_command,
}


#### utility functions

def get_config_default(config, name, default=None):
    return config[name] if name in config else default

def get_list_config_default(config, name, default=[]):
    if not name in config:
       return default;
    value = config[name]
    return value if isinstance(value,list) else [value]

def run(ctx, *args):
    run_env(ctx, None, *args)

def run_env(ctx, env, *args):
    log_path = ctx['log_path']
    logfile = ctx['logfile']
    l = []
    for e in args:
        if isinstance(e,list):
           l.extend(e) 
        else:
           l.append(e)

    print(' '.join(l))
    logfile.flush()
    subprocess.check_call(l, shell=False, stdout=logfile, stderr=logfile, env=env)


def run_shell(ctx,cmd):
    logfile = ctx['logfile']
    print(cmd)
    logfile.flush();
    subprocess.check_call(cmd, shell=True, stdout=logfile, stderr=logfile)

def fetch(ctx, url):
    print("fetch {}".format(url))
    run(ctx,'curl','-OL','-s',url)

def unpack(ctx, src_path, dest_path):
     path = get_package_path(src_path)
     ext = get_extension(path)
     if ext == '.gz' or ext == '.xz' or ext == '.tgz':
        run(ctx,'tar','xf',path,'-C',dest_path)
     else: 
        raise Exception("unsupported extension: {}".format(ext))

def get_package_path(path):
     files = os.listdir(path)
     if len(files) == 0:
         raise Exception("directory empty: {}".format(path))
     name = files[0]
     for e in files:
         p = "{}/{}".format(path,e)
         if os.path.isfile(p):
             return p;
     raise Exception("no files in {}".format(path))

def get_package_dir(path):
     if not path:
        raise Exception("path empty")

     files = os.listdir(path)
     if len(files) == 0:
         raise Exception("directory empty: {}".format(path))
     name = files[0]
     for e in files:
         p = "{}/{}".format(path,e)
         if os.path.isdir(p) and not e.startswith("."):
             return p;
     raise Exception("no directory in {}".format(path))

def rmdirs(path):
    if os.path.islink(path):
        print("remove by unlink {}".format(path))
        os.unlink(path)
    elif os.path.isdir(path):
        print("remove tree {}".format(path))
        shutil.rmtree(path)

def mkdir(path):
    if not os.path.isdir(path):
        print("mkdir {}".format(path))
        os.mkdir(path)

def mkdirs(path):
    if not os.path.isdir(path):
        print("mkdirs {}".format(path))
        os.makedirs(path, exist_ok = True)

def remkdirs(path):
    rmdirs(path)
    mkdirs(path)

def chdir(path):
    mkdir(path)
    print("chdir {}".format(path))
    os.chdir(path)

def symlink(src,dst):
    print("symlink {}->{}".format(dst,src))
    os.symlink(src, dst)

def check_stamp(ctx, stamp_name):
    name = ctx['name']
    stamp_dir = ctx['stamp_dir']
    stamp_path = get_stamp_path(stamp_dir, stamp_name)
    stamped = os.path.isfile(stamp_path)
    do = not stamped

    if stamped:
        print(f"STAGE {stamp_name.upper()} for {name} (already done)")
    else:
        print(f"\nSTAGE {stamp_name.upper()} for {name}\n")

    return do

def stamp(ctx, stage):
    stamp_dir = ctx['stamp_dir']
    path = get_stamp_path(stamp_dir, stage)
    mkdirs(os.path.dirname(path))
    print("stamp {} at path {}".format(stage, path))
    open(path, "w+")

def clear_stamp(ctx, stage):
    stamp_dir = ctx['stamp_dir']
    path = get_stamp_path(stamp_dir, stage)
    if os.path.exists(path):
        print("clear stamp {} at path {}".format(stage, path))
        os.remove(path)

def clear_at_stage(ctx, stage):
    index = stages.index(stage)
    clear_list = stages[index:]
    for stage in clear_list:
        clear_stamp(ctx, stage)

def resolve_stamps(ctx):
    if (ctx['reset']):
        clear_at_stage(ctx, 'download')
    elif (ctx['rebuild']):
        clear_at_stage(ctx, 'build_pre')
    elif (ctx['reinstall']):
        clear_at_stage(ctx, 'install')

def get_stamp_path(stamp_dir, stage):
    return "{}/{}.stamp".format(stamp_dir,stage)


def get_workspace_dir():
    out = subprocess.check_output(["git", "rev-parse", "--show-toplevel"])
    return out.strip().decode('utf-8')

def log_open(path):
    print("writing log to file {}".format(path))
    mkdirs(os.path.dirname(path))
    return open(path, 'w')

def listify(value):
    if isinstance(value,list):
        return value
    return [value]

def get_download_url_list(config):
    url = config['download_url']
    if isinstance(url,list):
        return [resolve_url(config, u) for u in url]
    return [resolve_url(config, url)]

def resolve_url(config, url):
    version = get_config_default(config, 'version')
    return Template(url).safe_substitute(version = version)

def get_install_source_dir(ctx):
    unpack_type = ctx['unpack_type']
    build_dir = ctx['build_dir']
    download_dir = ctx['download_dir']
    return get_package_dir(build_dir) if unpack_type else download_dir

def get_config(ctx, name):
    packages = ctx['packages']
    return packages[name]

def get_install_dir(ctx, name):
    config = get_config(ctx, name)

    install_root_dir = ctx['install_root_dir']
    install_root_type = ctx['install_root_type']
    version = config['version']
    mode = 'release'

    if install_root_type == "separate":
        install_dir = "{}/{}/{}/{}".format(install_root_dir, name, version, mode)
    elif install_root_type == "unified":
        install_dir = install_root_dir
    else:
        raise Exception("unknown install_root_type: {}".format(install_root_type));

    return install_dir;

class CopyTree:
    def __init__(self, filt, path_map):
        self.filt = filt
        self.path_map = path_map
    def copy(self, src, dst, sub=""):
        #print("COPY: ", src, " ",  sub)
        names = os.listdir(os.path.join(src, sub))
        for name in names:
            d = os.path.join(sub,name)
            src_path = os.path.join(src, d)
            if os.path.isdir(src_path):
                self.copy(src, dst, d)
            else:
                if not self.filt or self.filt(d):
                    if self.path_map:
                        dst_path = os.path.join(dst, self.path_map(d))
                    else:
                        dst_path = os.path.join(dst, d)

                    os.makedirs(os.path.dirname(dst_path), exist_ok=True)
                    print(src_path, "->", dst_path)
                    symlink(src_path, dst_path)

class Resolver:
    def __init__(self, ctx, resolver):
        self.pattern = re.compile(r'\$([_a-z][_a-z0-9]*)')
        self.ctx = ctx
        self.resolver = resolver

    def __call__(self, s):
        return re.sub(self.pattern, lambda m: self.resolver(self,self.ctx,m), s); 

def args_resolver(self, ctx, match):
    key = match.group(1)
    #print("KEY:",key)
    m = re.search("^([a-z0-9]+)_dir", key)
    if m:
        lib_name = m.group(1)
        d = get_install_dir(self.ctx, lib_name)
        return d
    if key == 'cores':
        return os.cpu_count()
    raise Exception("bad variable: {}".format(key))

def env_resolver(self, ctx, match):
    key = match.group(1)
    #print("KEY:",key)
    m = re.search("^([a-z0-9]+)_dir", key)
    if m:
        lib_name = m.group(1)
        d = get_install_dir(self.ctx, lib_name)
        return d
    raise Exception("bad variable: {}".format(key))

def pattern_list_match(pattern, path):
    for p in pattern:
        if p.search(path):
            return True
    return False

def is_archive(download_url):
    # TODO: improve need for this
    for url in download_url:
        if url.endswith(".tar.gz") or url.endswith(".tgz") or url.endswith('.xz'):
            return True;
    return False;

def get_extension(path):
    # gets the last extension .gz for .tar.gz
    name, ext = os.path.splitext(path)
    return ext

def source_path_map(s):
    if s.endswith(".h") or s.endswith(".hh") or s.endswith("hpp"):
        return s if s.startswith("include") else os.path.join("include",s)
    elif s.endswith(".c") or s.endswith(".cc") or s.endswith("cpp"):
        return s if s.startswith("src") else os.path.join("src",s)
    return s

def get_program_dir():
    arg0 = sys.argv[0];
    path = Path(arg0).resolve();
    dir = path.parent
    return dir

if __name__ == "__main__":
    main()

