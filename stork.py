#!/usr/bin/python3

import os
import platform
import re
import sys
import shutil
import subprocess
import json
import argparse
from pathlib import Path
from string import Template

stages = ['download',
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
        prog='install',
        description='3rd party lib installer')

    parser.add_argument(
        "-c", "--config",
        type=Path,
        default= "stork.json", 
        help="Path to configuration file (default: %(default)s)")
    parser.add_argument('--show', action='store_true', help='show command output instead of file log')
    parser.add_argument('--reinstall', action='store_true', help='reinstall package')
    parser.add_argument('--rebuild', action='store_true', help='rebuild package')
    parser.add_argument('--reset', action='store_true', help='reset all install steps for a package')
    parser.add_argument('--enable', action='store_true', help='enable package (overiding config file)')
    parser.add_argument('names', nargs='*', help='package names to install')
    args = parser.parse_args()

    options = {
        'config': args.config,
        'names': args.names,
        'show': args.show,
        'reinstall': args.reinstall,
        'rebuild': args.rebuild,
        'reset': args.reset,
        'enable': args.enable,
    }

    config_path = args.config
    print("using config file {}\n".format(config_path))
    f = open(config_path, 'r')
    configs = json.load(f)

    install(configs, options)



def install(arg, options):
    # get the workspace dir early before it changes
    workspace_dir = get_workspace_dir()

    if isinstance(arg,list):
        install_list(arg, options, profiles, workspace_dir)
        return 
    install_single(arg, options, profiles, workspace_dir)

def install_list(configs, options, profiles, workspace_dir):
    for config in configs:
        install_single(config, configs, options, profiles, workspace_dir)

def install_single(config, configs, options, profiles, workspace_dir):
    name = config['name']
    names = options['names']

    if len(names)!=0 and not name in names:
        return

    enable = get_config_default(config, 'enable' ,True) or options['enable']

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

    context = {
        'name': name,
        'configs': configs,
        'config': conf,
        'reset': options['reset'],
        'reinstall': options['reinstall'] or options['rebuild'] or options['reset'],
        'rebuild': options['rebuild'] or options['reset'],
        'enable_log': get_config_default(conf, 'enable_log', not options['show']),
        'version': version,
        'download_type': download_type,
        'download_url': get_download_url_list(config),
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
    }

    resolve_stamps(context)

    context['build_args_resolver'] = Resolver(context, args_resolver)
    context['build_env_resolver'] = Resolver(context, env_resolver)

    enable_log = context['enable_log']
    log_dir = context['log_dir'] = "{}/log".format(tpl_root_dir)
    log_path = context['log_path'] = "{}/{}.log".format(log_dir, name)
    context['logfile'] = log_open(log_path) if enable_log else None

    if check_stamp(context, "install"):
        do_install(context)
        stamp(context,'install')

def get_config_default(config, name, default=None):
    return config[name] if name in config else default

def get_list_config_default(config, name, default=[]):
    if not name in config:
       return default;
    value = config[name]
    return value if isinstance(value,list) else [value]

def do_install(context):
    name = context['name']
    build_dir = context['build_dir']
    build_subdir = context['build_subdir']
    install_dir = context['install_dir']
    install_type = context['install_type']
    install_root_type = context['install_root_type']

    if check_stamp(context, "build"):
        do_build(context)
        stamp(context,'build')

    if install_root_type == "separate":
        remkdirs(install_dir)

    if install_type:
        chdir(get_install_source_dir(context))
        if build_subdir:
            chdir(build_subdir)
        install_dispatch[install_type](context)
    else:
        print("no install step")

    print("library named {} installed at {}".format(name,install_dir))

def do_build(context):
    name = context['name']
    download_dir = context['download_dir']
    build_dir = context['build_dir']
    build_subdir = context['build_subdir']
    unpack_type = context['unpack_type']
    build_type = context['build_type']
    build_pre_command = context['build_pre_command']

    if check_stamp(context, "download"):
        do_download(context)
        stamp(context,'download')

    print("\nBUILDING {}".format(name))

    remkdirs(build_dir)

    if unpack_type:
        unpack_dispatch[unpack_type](context)

    if build_type:
        chdir(build_dir)
        chdir(get_package_dir("."))

        if build_pre_command and check_stamp(context, "build_pre"):
            do_pre_build(context)
            stamp(context,'build_pre')

        if build_type in build_dispatch:
            if build_subdir:
               chdir(build_subdir)
            build_dispatch[context['build_type']](context)
    else:
        print("no build step")
       
def do_download(context):
    name = context['name']
    download_type = context['download_type']
    download_dir = context['download_dir']

    remkdirs(download_dir)
    chdir(download_dir)
    download_dispatch[download_type](context)

def download_http(context):
    for url in context['download_url']:
        fetch(context, url)

def download_clone(context):
    for url in context['download_url']:
        run(context, 'git', 'clone', url)

def unpack_archive(context):
    unpack(context, context['download_dir'], context['build_dir'])

def unpack_clone(context):
    # for clone, just create a simlink in the build directory to the clone dir
    name = context['name']
    download_dir = context['download_dir']
    build_dir = context['build_dir']
    source_dir = get_package_dir(download_dir)
    symlink(source_dir, "{}/{}".format(build_dir,name))


def do_pre_build(context):
    name = context['name']
    build_pre_command = context['build_pre_command']
    run_shell(context,build_pre_command)

def build_make(context):
    make_build(context)

def build_cmake(context):
    top = os.getcwd()

    #chdir("build-static")
    #cmake_build(context, False)

    chdir(top)
    chdir("build")
    cmake_build(context)

def build_pre_command(context):
    cmd = context['build_pre_command']
    run_shell(context,cmd)

def build_command(context):
    #run_shell(context, context['build_command'])
    build_command = context['build_command']
    install_dir = context['install_dir']
    cores = os.cpu_count()
    cmd = Template(build_command).safe_substitute(install_dir = install_dir, cores = cores)
    run_shell(context,cmd)

def install_make(context):
    run(context, 'make','install')

def install_cmake(context):
    chdir('build')
    run(context, 'ninja','install')

def install_copy(context):
    install_dir = context['install_dir']
    pattern = context['install_copy_pattern']
    install_copy_map_source = context['install_copy_map_source']
    source_dir = get_install_source_dir(context)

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

def do_configure(context):
    name = context['name']
    resolver = context['build_args_resolver']
    abs_install_dir = os.path.abspath(context['install_dir'])
    build_options = context['build_options']

    print("CONFIGURE {}".format(name))

    args = []
    args.extend(context['build_args'])
    
    if isinstance(build_options, dict):
        flags = {}
        flags.update(build_options)
        args.extend(["{}={}".format(k,v) if v else k for (k,v) in flags.items()]);
    elif isinstance(build_options, list):
        args.extend(build_options)

    env = context['build_env'] 
    renv = {k:resolver(v) for (k,v) in env.items()}

    #run_env(context, renv, './configure',"--prefix={}".format(abs_install_dir), args)

    # TODO, fix
    l = ['./configure',"--prefix={}".format(abs_install_dir)]
    if args:
       l.extend(args)


    # TODO: fix
    if context['name'] == "curl" and platform.system() == "Darwin":
        l.append("--with-secure-transport")
    else:
        l.append("--with-openssl")

    cmd = " ".join(l)
    run_shell(context, cmd)


#### dispatch functions


def make_build(context):
    name = context['name']
    build_dir = context['build_dir']
    cores = os.cpu_count()

    if check_stamp(context, "configure"):
        do_configure(context)
        stamp(context, 'configure')

    run(context, 'make',"-j{}".format(cores))

def cmake_build(context):
    static = context['static']
    resolver = context['build_args_resolver']
    options = context['build_options']
    cmake_options = context['cmake_build_options']
    deps = context['deps']

    flags = {
        'CMAKE_INSTALL_PREFIX' : context['install_dir'],
        'CMAKE_BUILD_TYPE': 'Release',
    }

    # TODO: add to any existing from options
    include_path = []
    library_path = []
    if deps:
        for name in deps:
            install_dir = get_install_dir(context, name)
            include_path.append("{}/include".format(install_dir))
            library_path.append("{}/lib".format(install_dir))

        flags["CMAKE_INCLUDE_PATH"] = ';'.join(include_path)
        flags["CMAKE_LIBRARY_PATH"] = ';'.join(library_path)

    if not static:
       flags['BUILD_SHARED_LIBS'] = 'TRUE'
       flags['CMAKE_POSITION_INDEPENDENT_CODE'] = 'TRUE'

    args = []
    args.extend(context['build_args'])

    flags.update(cmake_options)
    flags.update(options)
    args.extend(["-D{}={}".format(k,v) for (k,v) in flags.items()])

    rargs = [resolver(a) for a in args]

    run(context, 'cmake', '-G Ninja', rargs, '..')
    run(context, 'ninja')


def install_command(context):
    install_dir = context['install_dir']
    install_command = context['install_command']
    cmd = Template(install_command).safe_substitute(install_dir = install_dir)
    run_shell(context,cmd)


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


def run(context, *args):
    run_env(context, None, *args)

def run_env(context, env, *args):
    logfile = context['logfile']
    l = []
    for e in args:
        if isinstance(e,list):
           l.extend(e) 
        else:
           l.append(e)

    print(' '.join(l))
    subprocess.check_call(l, shell=False, stdout=logfile, stderr=logfile, env=env)

def run_shell(context,cmd):
    logfile = context['logfile']
    print(cmd)
    subprocess.check_call(cmd, shell=True, stdout=logfile, stderr=logfile)

def fetch(context, url):
    print("fetch {}".format(url))
    run(context,'curl','-OL','-s',url)

def unpack(context, src_path, dest_path):
     path = get_package_path(src_path)
     ext = get_extension(path)
     if ext == '.gz' or ext == '.xz' or ext == '.tgz':
        run(context,'tar','xf',path,'-C',dest_path)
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

def check_stamp(context, stamp_name):
    name = context['name']
    stamp_dir = context['stamp_dir']
    stamp_path = get_stamp_path(stamp_dir, stamp_name)
    stamped = os.path.isfile(stamp_path)
    if stamped:
        print("stage {} already done".format(name, stamp_name))

    do = not stamped

    if do:
        print("STAGE {}".format(stamp_name))

    return do

def stamp(context, stage):
    stamp_dir = context['stamp_dir']
    path = get_stamp_path(stamp_dir, stage)
    mkdirs(os.path.dirname(path))
    print("stamp {} at path {}".format(stage, path))
    open(path, "w+")

def clear_stamp(context, stage):
    stamp_dir = context['stamp_dir']
    path = get_stamp_path(stamp_dir, stage)
    if os.path.exists(path):
        print("clear stamp {} at path {}".format(stage, path))
        os.remove(path)

def clear_at_stage(context, stage):
    index = stages.index(stage)
    clear_list = stages[index:]
    for stage in clear_list:
        clear_stamp(context, stage)

def resolve_stamps(context):
    if (context['reset']):
        clear_at_stage(context, 'download')
    elif (context['rebuild']):
        clear_at_stage(context, 'build_pre')
    elif (context['reinstall']):
        clear_at_stage(context, 'install')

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

def get_install_source_dir(context):
    unpack_type = context['unpack_type']
    build_dir = context['build_dir']
    download_dir = context['download_dir']
    return get_package_dir(build_dir) if unpack_type else download_dir

def get_config(context, name):
    if not name:
        return context['config']
    matches = [x for x in context['configs'] if x['name'] == name]
    if len(matches)>1:
        raise Exception("multiple items with same name {}".format(name))
    return matches[0]

def get_install_dir(context, name):
    config = get_config(context, name)

    install_root_dir = context['install_root_dir']
    install_root_type = context['install_root_type']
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
    def __init__(self, context, resolver):
        self.pattern = re.compile(r'\$([_a-z][_a-z0-9]*)')
        self.context = context
        self.resolver = resolver

    def __call__(self, s):
        return re.sub(self.pattern, lambda m: self.resolver(self,self.context,m), s); 

def args_resolver(self, context, match):
    key = match.group(1)
    #print("KEY:",key)
    m = re.search("^([a-z0-9]+)_dir", key)
    if m:
        lib_name = m.group(1)
        d = get_install_dir(self.context, lib_name)
        return d
    if key == 'cores':
        return os.cpu_count()
    raise Exception("bad variable: {}".format(key))

def env_resolver(self, context, match):
    key = match.group(1)
    #print("KEY:",key)
    m = re.search("^([a-z0-9]+)_dir", key)
    if m:
        lib_name = m.group(1)
        d = get_install_dir(self.context, lib_name)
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

if __name__ == "__main__":
    main()

