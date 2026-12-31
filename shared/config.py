
# Standard
import os


####################################################################################################
# 000 - CREDENTIALS 
####################################################################################################



# 'Prod env' or 'Dev env'
sports_db_admin_host=os.environ.get('basketball_host') or os.environ.get('sports_db_admin_host')
sports_db_admin_db=os.environ.get('basketball_db') or os.environ.get('sports_db_admin_db')
sports_db_admin_user=os.environ.get('basketball_user') or os.environ.get('sports_db_admin_user')
sports_db_admin_pw=os.environ.get('basketball_pw') or os.environ.get('sports_db_admin_pw')
sports_db_admin_port=os.environ.get('basketball_port') or os.environ.get('sports_db_admin_port')



season_start=os.environ.get('season_start')
season_end=os.environ.get('season_end')


# # prod env 
# sports_db_admin_host=os.environ.get('basketball_host')
# sports_db_admin_db=os.environ.get('basketball_db')
# sports_db_admin_user=os.environ.get('basketball_user')
# sports_db_admin_pw=os.environ.get('basketball_pw')
# sports_db_admin_port=os.environ.get('basketball_port')


# # dev env
# sports_db_admin_host=os.environ.get('sports_db_admin_host')
# sports_db_admin_db='basketball'
# sports_db_admin_user=os.environ.get('sports_db_admin_user')
# sports_db_admin_pw=os.environ.get('sports_db_admin_pw')
# sports_db_admin_port=os.environ.get('sports_db_admin_port')


dbconfig = {
    "host":sports_db_admin_host,
    "database":sports_db_admin_db,
    "user":sports_db_admin_user,
    "password":sports_db_admin_pw,
    "port":sports_db_admin_port
}

def get_creds():
	return dbconfig

def get_season_dates():
    return season_start,season_end